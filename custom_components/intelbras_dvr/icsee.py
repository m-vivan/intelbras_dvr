"""Gravações do cartão das câmeras iCSee/XMEye, pelo protocolo DVRIP (porta 34567).

Só leitura: entra, lista e baixa. O acesso (endereço, usuário e senha) é o que a
integração `icsee_ptz` já guarda, então nada é pedido de novo nem copiado.

O vídeo vem em H.264/H.265 bruto e é só empacotado em HLS, sem conversão: um
Raspberry Pi não converte 2304x2592 em tempo real.

Protocolo conferido numa X6E-WEQ em 29/12/2026 e no projeto Moxnatiy/hass-xmeye (MIT).
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import re
import struct
import tempfile
import threading
import time as clock
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from fractions import Fraction

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er

from .const import (
    DOMAIN,
    LOGIN_LOCKOUT_BACKOFF,
    RECORDINGS_TTL_PAST,
    RECORDINGS_TTL_TODAY,
    TAPO_CAMERAS,
)
from .playback import LEAD_SEGMENTS, PLAYLIST, SEGMENT_SECONDS, Playback, PlaybackError
from .spans import joined, merged

_LOGGER = logging.getLogger(__name__)

ICSEE_DOMAIN = "icsee_ptz"
CAMERAS = f"{DOMAIN}_icsee"
DEFAULT_PORT = 34567

LOGIN, PLAY, CLAIM, SEARCH = 1000, 1420, 1424, 1440
MEDIA = (1422, 1426)
OK = (100, 110, 111, 515)
NOTHING_FOUND = 109
WRONG_LOGIN = (106, 203, 204, 205, 206)
# A câmera devolve no máximo isto por consulta e não avisa que há mais.
PAGE = 64
TIMEOUT = 12
# Falhas seguidas, sem nenhum quadro novo, antes de desistir.
RETRIES = 2
RETRY_SECONDS = 3
# "Pedido inválido": a câmera recusa o começo exato do arquivo, e também uma segunda reprodução.
REFUSED = 103
# Ela também recusa pedidos nos primeiros segundos de cada arquivo (em 2 s recusa, em 5 s aceita).
# Esse começo sai da lista: a linha do tempo mostra a falta e o vídeo emenda no que vem depois.
HEAD_SECONDS = 5
# Quanto avançar em cada tentativa de abrir um arquivo.
OFFSETS = (0, 0, 3)
# Pausa entre um arquivo e outro. Cada um tem a sua conexão: na mesma, a câmera recusa o segundo.
SWITCH_SECONDS = 1
# Depois de falhar, a câmera fica este tempo sem receber pedidos: insistir a derruba.
REST_SECONDS = 30
# Segmentos prontos com que uma reprodução dá a vez a outro pedido.
YIELD_SEGMENTS = 5
# Quanto esperar a câmera parar de enviar antes de fechar a conexão.
STOP_SECONDS = 3
QUIET_SECONDS = 0.5
# Quanto esperar o Home Assistant largar o ao vivo, e a folga que a câmera ganha depois disso.
LIVE_SECONDS = 5
LIVE_REST = 1
# Menor distância entre dois quadros, em milissegundos.
MIN_STEP = 10

_HEADER = struct.Struct("<BBBBIIBBHI")
_TIME = "%Y-%m-%d %H:%M:%S"
_EVENT_RE = re.compile(r"\[([A-Z*])\]\[@")
_START = re.compile(b"\x00\x00\x01")
_CODECS = {2: "h264", 3: "hevc"}
_HEADERS = {0xFC: 16, 0xFE: 16, 0xFD: 8, 0xFA: 8, 0xF9: 8}
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


class IcseeError(Exception):
    """A câmera não respondeu como devia."""


class IcseeLoginError(IcseeError):
    """A câmera recusou o acesso."""


class IcseeBusy(IcseeError):
    """A câmera recusou abrir a gravação."""


class IcseeResting(IcseeError):
    """A câmera falhou há pouco e está em descanso."""


@dataclass(frozen=True)
class Recording:
    """Um arquivo do cartão."""

    name: str
    start: datetime
    end: datetime
    motion: bool


@dataclass
class Frame:
    """Um quadro de vídeo; só os quadros-chave trazem codec, taxa e hora."""

    data: bytes
    key: bool
    codec: str | None = None
    fps: int = 0
    stamp: datetime | None = None


def sofia_hash(password: str) -> str:
    """O resumo de senha que o protocolo usa."""
    digest = hashlib.md5(password.encode()).digest()  # noqa: S324 - exigido pelo protocolo
    return "".join(_ALPHABET[(digest[i] + digest[i + 1]) % 62] for i in range(0, 16, 2))


def _stamp(value: int) -> datetime | None:
    try:
        return datetime(
            2000 + (value >> 26 & 63), value >> 22 & 15, value >> 17 & 31,
            value >> 12 & 31, value >> 6 & 63, value & 63,
        )
    except ValueError:
        return None


class Demuxer:
    """Junta os pacotes e devolve os quadros de vídeo inteiros."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Frame]:
        buffer = self._buffer
        buffer += data
        frames: list[Frame] = []
        at = 0
        while len(buffer) - at >= 8:
            size = _HEADERS.get(buffer[at + 3]) if buffer[at:at + 3] == b"\x00\x00\x01" else None
            if size is None:
                # Fora de sincronia: procura o próximo começo de quadro.
                found = buffer.find(b"\x00\x00\x01", at + 1)
                at = found if found >= 0 else len(buffer) - 2
                continue
            if len(buffer) - at < size:
                break
            kind = buffer[at + 3]
            if size == 16:
                length = int.from_bytes(buffer[at + 12:at + 16], "little")
            elif kind == 0xFD:
                length = int.from_bytes(buffer[at + 4:at + 8], "little")
            else:
                length = int.from_bytes(buffer[at + 6:at + 8], "little")
            if len(buffer) - at < size + length:
                break
            if kind in (0xFC, 0xFD):
                key = kind == 0xFC
                body = bytes(buffer[at + size:at + size + length])
                frames.append(
                    Frame(
                        body, True, _CODECS.get(buffer[at + 4] & 15), buffer[at + 5] & 31,
                        _stamp(int.from_bytes(buffer[at + 8:at + 12], "little")),
                    )
                    if key else Frame(body, False)
                )
            at += size + length
        del buffer[:at]
        return frames


class Connection:
    """Uma sessão na câmera, sempre dentro da vez de `IcseeCamera.turn`.

    Nunca pare de ler no meio de um download: o envio preso trava a câmera inteira.
    """

    def __init__(self, camera: IcseeCamera) -> None:
        self._camera = camera
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._session = 0
        self._sequence = 0

    async def __aenter__(self) -> Connection:
        camera = self._camera
        camera.check_blocked()
        try:
            async with asyncio.timeout(TIMEOUT):
                self._reader, self._writer = await asyncio.open_connection(camera.host, camera.port)
            reply = await self.request(LOGIN, {
                "EncryptType": "MD5", "LoginType": "DVRIP-Web",
                "PassWord": sofia_hash(camera.password), "UserName": camera.username,
            })
        except (TimeoutError, OSError, asyncio.IncompleteReadError) as err:
            await self.__aexit__()
            camera.rest()
            raise IcseeError(f"a câmera não respondeu ({type(err).__name__})") from err
        except BaseException:
            await self.__aexit__()
            raise
        code = reply.get("Ret")
        if code not in OK:
            await self.__aexit__()
            if code in WRONG_LOGIN:
                camera.block()
                raise IcseeLoginError(f"a câmera recusou o acesso (código {code})")
            raise IcseeError(f"a câmera não aceitou a conexão (código {code})")
        return self

    async def __aexit__(self, *_exc) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()

    async def send(self, message: int, body: dict) -> None:
        if self._writer is None:
            raise ConnectionResetError("conexão fechada")
        data = json.dumps({"SessionID": f"0x{self._session:08X}", **body}).encode() + b"\n\x00"
        self._writer.write(
            _HEADER.pack(0xFF, 0, 0, 0, self._session, self._sequence, 0, 0, message, len(data)) + data
        )
        self._sequence += 1
        await self._writer.drain()

    async def read(self, limit: float = TIMEOUT) -> tuple[int, bytes]:
        async with asyncio.timeout(limit):
            head = _HEADER.unpack(await self._reader.readexactly(_HEADER.size))
            if head[0] != 0xFF or head[9] > 16 * 1024 * 1024:
                raise IcseeError("resposta fora do protocolo")
            body = await self._reader.readexactly(head[9])
        self._session = head[4] or self._session
        return head[8], body

    async def request(self, message: int, body: dict) -> dict:
        """Pede e espera a resposta, que é sempre o número do pedido mais um."""
        await self.send(message, body)
        async with asyncio.timeout(TIMEOUT):
            while True:
                kind, data = await self.read()
                if kind == message + 1:
                    break
        try:
            reply = json.loads(data.rstrip(b"\x00\n") or b"{}")
        except ValueError as err:
            raise IcseeError("resposta ilegível") from err
        if not isinstance(reply, dict):
            raise IcseeError("resposta ilegível")
        return reply


@dataclass
class IcseeCamera:
    """O cartão de uma câmera, com a lista de cada dia guardada por um tempo."""

    host: str
    port: int
    username: str
    password: str = field(repr=False)
    channel: int = 0
    blocked_until: float = 0
    resting_until: float = 0
    waiting: int = 0
    # O ao vivo e uma gravação juntos são mais do que ela aguenta.
    drops_live = True
    _days: dict[date, tuple[float, list[Recording]]] = field(default_factory=dict, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    _turn: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    def check_blocked(self) -> None:
        # Insistir com a senha errada tranca a conta na câmera, e aí cai até o ao vivo.
        if clock.monotonic() < self.blocked_until:
            raise IcseeLoginError("a câmera recusou o acesso há pouco; nova tentativa em até 5 minutos")
        if clock.monotonic() < self.resting_until:
            raise IcseeResting("a câmera parou de responder; tente de novo em meio minuto")

    def rest(self) -> None:
        self.resting_until = clock.monotonic() + REST_SECONDS

    @asynccontextmanager
    async def turn(self):
        """A vez de falar com a câmera: uma conexão nossa por vez."""
        self.waiting += 1
        try:
            await self._turn.acquire()
        finally:
            self.waiting -= 1
        try:
            yield
        finally:
            self._turn.release()

    def block(self) -> None:
        self.blocked_until = clock.monotonic() + LOGIN_LOCKOUT_BACKOFF

    def connect(self) -> Connection:
        return Connection(self)

    def playback(self, hass: HomeAssistant, start: datetime, end: datetime, recordings) -> IcseePlayback:
        return IcseePlayback(hass, self, start, end, recordings)

    async def day(self, day: date, today: date) -> list[Recording]:
        """O que há gravado num dia, na ordem."""
        ttl = RECORDINGS_TTL_PAST if day < today else RECORDINGS_TTL_TODAY
        async with self._lock:
            kept = self._days.get(day)
            if kept and clock.monotonic() - kept[0] < ttl:
                return kept[1]
            try:
                found = await self._search(day)
            except (TimeoutError, OSError, asyncio.IncompleteReadError) as err:
                raise IcseeError(f"a câmera não respondeu ({type(err).__name__})") from err
            while len(self._days) >= 14:
                self._days.pop(next(iter(self._days)))
            self._days.pop(day, None)
            self._days[day] = (clock.monotonic(), found)
            return found

    async def _search(self, day: date) -> list[Recording]:
        begin = datetime.combine(day, time.min)
        end = begin + timedelta(days=1, seconds=-1)
        found: dict[str, Recording] = {}
        async with self.turn(), Connection(self) as conn:
            while True:
                reply = await conn.request(SEARCH, {
                    "Name": "OPFileQuery",
                    "OPFileQuery": {
                        "BeginTime": begin.strftime(_TIME), "EndTime": end.strftime(_TIME),
                        "Channel": self.channel, "DriverTypeMask": "0x0000FFFF", "Event": "*",
                        "StreamType": "0x00000000", "Type": "h264",
                    },
                })
                code = reply.get("Ret")
                if code == NOTHING_FOUND:
                    break
                if code not in OK:
                    raise IcseeError(f"a câmera não listou as gravações (código {code})")
                page = reply.get("OPFileQuery") or []
                fresh = [rec for rec in map(_recording, page) if rec and rec.name not in found]
                found.update((rec.name, rec) for rec in fresh)
                # Página cheia quer dizer que há mais, a partir do último arquivo.
                if len(page) < PAGE or not fresh or fresh[-1].start < begin:
                    break
                begin = fresh[-1].start
        playable = (
            replace(rec, start=rec.start + timedelta(seconds=HEAD_SECONDS)) for rec in found.values()
        )
        return sorted((rec for rec in playable if rec.end > rec.start), key=lambda rec: rec.start)


def _recording(item: dict) -> Recording | None:
    try:
        name = item["FileName"]
        start, end = (datetime.strptime(item[key], _TIME) for key in ("BeginTime", "EndTime"))
    except (KeyError, TypeError, ValueError):
        return None
    event = _EVENT_RE.search(name)
    return Recording(name, start, end, bool(event and event[1] == "M")) if end > start else None


def camera_for(hass: HomeAssistant, user, entity_id: str) -> IcseeCamera:
    """A câmera iCSee por trás de uma entidade que este usuário pode ver."""
    if user is not None and not user.permissions.check_entity(entity_id, POLICY_READ):
        raise Unauthorized(entity_id=entity_id)
    if tapo := hass.data.get(TAPO_CAMERAS, {}).get(entity_id):
        return tapo
    known = er.async_get(hass).async_get(entity_id)
    entry = known and known.config_entry_id and hass.config_entries.async_get_entry(known.config_entry_id)
    if not entry or entry.domain != ICSEE_DOMAIN:
        raise IcseeError(f"{entity_id} não é uma câmera iCSee nem uma Tapo configurada aqui")
    data = entry.data
    wanted = (
        data[CONF_HOST], int(data.get(CONF_PORT) or DEFAULT_PORT),
        data.get(CONF_USERNAME) or "admin", data.get(CONF_PASSWORD) or "",
        int(entry.options.get("channel") or 0),
    )
    cameras = hass.data.setdefault(CAMERAS, {})
    camera = cameras.get(entry.entry_id)
    if camera is None or (camera.host, camera.port, camera.username, camera.password, camera.channel) != wanted:
        camera = cameras[entry.entry_id] = IcseeCamera(*wanted)
    return camera


async def async_release_live(hass: HomeAssistant, entity_id: str) -> None:
    """Encerra o ao vivo que o Home Assistant puxa da câmera, antes de pedir uma gravação.

    Ele o mantém por meio minuto depois que o último player sai, e as duas coisas juntas são
    mais do que a câmera aguenta. Quem ainda estiver assistindo o reabre sozinho.
    """
    state = hass.states.get(entity_id)
    if state and state.state == STATE_UNAVAILABLE:
        raise IcseeError("a câmera está fora do ar; tente de novo em alguns minutos")
    registry = er.async_get(hass)
    known = registry.async_get(entity_id)
    component = hass.data.get("camera")
    if known is None or component is None:
        return
    streams = []
    for entry in er.async_entries_for_config_entry(registry, known.config_entry_id):
        entity = component.get_entity(entry.entity_id) if entry.domain == "camera" else None
        stream = getattr(entity, "stream", None)
        if stream is not None and stream.outputs():
            streams.append(hass.async_create_task(stream.stop()))
    if streams:
        # Uma leitura parada pode demorar a sair; ela termina sozinha, sem prender o pedido.
        await asyncio.wait(streams, timeout=LIVE_SECONDS)
        await asyncio.sleep(LIVE_REST)


def clean_units(data: bytes) -> bytes:
    """As unidades do quadro sem o enchimento de zeros, que estraga o MP4."""
    starts = [match.start() for match in _START.finditer(data)]
    out = bytearray()
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(data)
        unit = data[start + 3:end].rstrip(b"\x00")
        if unit:
            out += b"\x00\x00\x00\x01" + unit
    return bytes(out)


class HlsWriter:
    """Quadros entram, segmentos HLS saem, sem decodificar nada. Roda fora do laço de eventos."""

    def __init__(self, folder: str) -> None:
        self._folder = folder
        self._lock = threading.Lock()
        self._closed = False
        self._template = None
        self._out = None
        self._stream = None
        self._last = -MIN_STEP

    def _open(self, codec: str, data: bytes) -> None:
        import av  # noqa: PLC0415 - vem com a integração stream e pesa para importar

        self._template = av.open(io.BytesIO(data), format=codec)
        self._out = av.open(
            os.path.join(self._folder, PLAYLIST), "w", format="hls",
            options={
                "hls_time": str(SEGMENT_SECONDS), "hls_list_size": "0", "hls_playlist_type": "event",
                "hls_segment_type": "fmp4", "hls_fmp4_init_filename": "init.mp4",
                "hls_segment_filename": os.path.join(self._folder, "s%05d.m4s"),
            },
        )
        self._stream = self._out.add_stream_from_template(self._template.streams.video[0])
        if codec == "hevc":
            # Os aparelhos da Apple recusam o hev1, que é o padrão do ffmpeg.
            stream = self._stream
            # O PyAV 19.1 mudou isto de lugar; o Home Assistant ainda usa o 19.0.
            (stream.cctx if hasattr(type(stream), "cctx") else stream).codec_tag = "hvc1"

    def add(self, codec: str, batch: list[tuple[bytes, bool, float]]) -> None:
        with self._lock:
            if self._closed:
                return
            for data, key, seconds in batch:
                data = clean_units(data)
                if not data:
                    continue
                if self._out is None:
                    if not key:
                        continue
                    self._open(codec, data)
                import av  # noqa: PLC0415

                packet = av.Packet(data)
                packet.stream = self._stream
                packet.time_base = Fraction(1, 1000)
                self._last = max(int(seconds * 1000), self._last + MIN_STEP)
                packet.pts = packet.dts = self._last
                packet.is_keyframe = key
                self._out.mux(packet)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._out is not None:
                self._out.close()
            if self._template is not None:
                self._template.close()


class Pace:
    """Dá hora a cada quadro: a câmera só marca os quadros-chave, e só com segundos inteiros."""

    def __init__(self, fps: int) -> None:
        self._period = 1 / max(fps, 1)
        self._first: float | None = None
        self._frames = 0
        self._at = 0.0

    def next(self, stamp: float | None) -> float:
        if stamp is not None:
            if self._first is None or abs(stamp - self._at) > 1.5:
                # Começo, ou um salto de verdade na gravação.
                self._first, self._frames, self._at = stamp, 0, stamp
            elif stamp - self._first >= 4:
                # A taxa anunciada não é exata; a medida é. O resto da diferença sai aos poucos,
                # sem um tranco na imagem.
                drift = max(-0.1, min(0.1, (stamp - self._at) / 10))
                self._period = (stamp - self._first) / self._frames * (1 + drift)
        now = self._at
        self._at += self._period
        self._frames += 1
        return now


class IcseePlayback(Playback):
    """Um trecho do cartão, arquivo após arquivo, para um player."""

    silent = "a câmera não mandou vídeo"

    def __init__(
        self, hass: HomeAssistant, camera: IcseeCamera, start: datetime, end: datetime,
        recordings: list[Recording],
    ) -> None:
        super().__init__(hass, None, camera.channel + 1, start, end)
        self.camera = camera
        self.codec: str | None = None
        # Onde o vídeo começa de fato: no quadro-chave anterior ao momento pedido.
        self.at: float | None = None
        self._midnight = datetime.combine(start.date(), time.min)
        self._ranges = merged(((rec.start, rec.end) for rec in recordings), self._midnight, 2)
        self._queue = [rec for rec in recordings if rec.end > start and rec.start < end]
        self._writer: HlsWriter | None = None
        # Um só relógio do começo ao fim: recomeçar a cada arquivo amontoaria quadros na emenda.
        self._pace: Pace | None = None
        self._paused = False

    async def async_start(self) -> None:
        self.folder = await self.hass.async_add_executor_job(tempfile.mkdtemp, None, f"{DOMAIN}_")
        self._writer = HlsWriter(self.folder)
        self._task = self.hass.async_create_background_task(
            self._feed(), f"{DOMAIN} icsee {self.token[:6]}"
        )
        await self._ready()

    def _second(self, moment: datetime) -> float:
        return (moment - self._midnight).total_seconds()

    def _place(self, second: float) -> float:
        """A posição de um segundo do dia no vídeo, que não tem os buracos da gravação."""
        return joined(self._ranges, second) - joined(self._ranges, self.at)

    async def _feed(self) -> None:
        try:
            await self._download()
        except IcseeError as err:
            self.error = str(err)
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Falha ao preparar a gravação da câmera")
            self.error = f"falha ao preparar o vídeo ({type(err).__name__})"
        finally:
            # Protegido: o cancelamento não pode deixar o arquivo aberto numa pasta apagada.
            await asyncio.shield(self.hass.async_add_executor_job(self._writer.close))
        if self.error:
            _LOGGER.warning("Gravação de %s: %s", self.camera.host, self.error)

    async def _download(self) -> None:
        # O último quadro-chave entregue; é dele que se retoma.
        reached = self.start - timedelta(seconds=1)
        failures = 0
        refusals = 0
        queue = list(self._queue)
        while queue and not self._closed:
            if reached >= self.start and await self._ahead() > LEAD_SEGMENTS // 2:
                # Vídeo de sobra: a câmera descansa, sem conexão aberta, até o player chegar perto.
                await asyncio.sleep(0.4)
                continue
            before = reached
            try:
                async with self.camera.turn():
                    if self._closed:
                        return
                    async with self.camera.connect() as conn:
                        async for stamp in self._file(conn, queue[0], reached, OFFSETS[refusals]):
                            reached = stamp
                            failures = 0
                refusals = 0
                if not self._paused:
                    queue.pop(0)
                    if queue and not self._closed:
                        await asyncio.sleep(SWITCH_SECONDS)
            except (IcseeLoginError, IcseeResting):
                raise
            except IcseeBusy:
                refusals += 1
                if refusals >= len(OFFSETS):
                    raise
                await asyncio.sleep(refusals)
            except (IcseeError, TimeoutError, OSError, asyncio.IncompleteReadError) as err:
                failures = 1 if reached > before else failures + 1
                _LOGGER.debug("Conexão com %s caiu (%s); retomando de %s", self.camera.host, err, reached)
                if failures >= RETRIES or clock.monotonic() < self.camera.resting_until:
                    self.camera.rest()
                    raise IcseeError("a câmera parou de responder") from err
                await asyncio.sleep(RETRY_SECONDS)

    async def _enough(self) -> bool:
        """Se é hora de parar no próximo quadro-chave: vídeo de sobra, ou alguém esperando a vez."""
        ahead = await self._ahead()
        return ahead > LEAD_SEGMENTS or (self.camera.waiting > 0 and ahead > YIELD_SEGMENTS)

    async def _claim(self, conn: Connection, rec: Recording, begin: datetime) -> dict | None:
        """Abre o arquivo; devolve o pedido aceito, ou nada se o arquivo não existe mais."""
        what = {
            "StartTime": begin.strftime(_TIME), "EndTime": rec.end.strftime(_TIME),
            "Parameter": {
                "PlayMode": "ByName", "FileName": rec.name, "StreamType": 0, "Value": 0,
                "TransMode": "TCP",
            },
        }
        reply = await conn.request(
            CLAIM, {"Name": "OPPlayBack", "OPPlayBack": {"Action": "Claim", **what}}
        )
        code = reply.get("Ret")
        if code in OK:
            return what
        _LOGGER.debug("A câmera não abriu %s em %s: %s", rec.name, what["StartTime"], code)
        if code == REFUSED:
            raise IcseeBusy("a câmera recusou esta gravação; tente de novo em instantes")
        # Um arquivo apagado pela câmera nesse meio-tempo não derruba os seguintes.
        return None

    async def _file(self, conn: Connection, rec: Recording, reached: datetime, offset: int):
        """Entrega um arquivo aos segmentos; devolve a hora de cada quadro-chave aceito."""
        self._paused = False
        again = reached >= self.start
        begin = max(rec.start, min(max(reached, self.start), rec.end - timedelta(seconds=1)))
        what = await self._claim(conn, rec, min(begin + timedelta(seconds=offset), rec.end - timedelta(seconds=1)))
        if what is None:
            return
        await conn.send(PLAY, {"Name": "OPPlayBack", "OPPlayBack": {"Action": "DownloadStart", **what}})
        demuxer = Demuxer()
        skipping = True
        got = False
        ended = False
        done = False
        while not done:
            kind, data = await conn.read()
            if self._closed:
                break
            if kind not in MEDIA:
                continue
            if not data:
                if got:
                    ended = True
                    break
                got = True
                continue
            got = True
            batch = []
            keys = []
            for frame in demuxer.feed(data):
                stamp = None
                if frame.key:
                    if frame.stamp and frame.stamp >= self.end:
                        done = True
                        break
                    # Ao retomar, a câmera repete o grupo de quadros que o player já tem.
                    skipping = (
                        frame.stamp is None or frame.stamp < rec.start or (again and frame.stamp <= reached)
                    )
                    if skipping:
                        continue
                    if self.at is not None and await self._enough():
                        # Este grupo fica inteiro para a próxima vez.
                        self._paused = done = True
                        break
                    if frame.codec is None:
                        raise IcseeError("formato de vídeo desconhecido")
                    self.codec = self.codec or frame.codec
                    if frame.codec != self.codec:
                        raise IcseeError("o formato do vídeo mudou no meio da gravação")
                    stamp = self._second(frame.stamp)
                    if self.at is None:
                        self.at = stamp
                    self._pace = self._pace or Pace(frame.fps)
                    keys.append(frame.stamp)
                elif skipping:
                    continue
                second = self._pace.next(stamp)
                batch.append((frame.data, frame.key, self._place(second)))
            if batch:
                await self.hass.async_add_executor_job(self._writer.add, self.codec, batch)
            for stamp in keys:
                yield stamp
        await conn.send(PLAY, {"Name": "OPPlayBack", "OPPlayBack": {"Action": "DownloadStop", **what}})
        if not ended:
            await self._quiet(conn)

    async def _quiet(self, conn: Connection) -> None:
        """Lê o que ainda vier: fechar no meio do envio deixa a câmera presa a esta reprodução."""
        limit = clock.monotonic() + STOP_SECONDS
        try:
            while clock.monotonic() < limit:
                kind, data = await conn.read(QUIET_SECONDS)
                if kind in MEDIA and not data:
                    return
        except TimeoutError:
            return

    async def async_close(self) -> None:
        self._closed = True
        if self._task and not self._task.done():
            # Dá tempo de encerrar a reprodução na câmera antes de cortar.
            await asyncio.wait({self._task}, timeout=STOP_SECONDS + 2)
            if not self._task.done():
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
        await super().async_close()


async def async_prepare(
    camera: IcseeCamera, hass: HomeAssistant, start: datetime, end: datetime, today: date
) -> IcseePlayback:
    """Monta a reprodução de um trecho; `start` e `end` são a hora local da câmera."""
    try:
        recordings = await camera.day(start.date(), today)
    except IcseeError as err:
        raise PlaybackError(str(err)) from err
    session = camera.playback(hass, start, end, recordings)
    if not session._queue:
        raise PlaybackError("nada gravado nesse momento")
    return session
