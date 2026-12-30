"""Gravações do cartão das câmeras Tapo, pela rede local (portas 443 e 8800).

Só leitura: entra, lista e baixa. Usa a senha da conta TP-Link, que a câmera exige para
entregar as gravações; nada passa pela internet. O vídeo é só empacotado em HLS, como o
das iCSee, sem conversão.

Não depende do pytapo: ele traz o python-kasa, que disputa versão com a integração oficial
da TP-Link. O protocolo vem do projeto JurajNyiri/pytapo (MIT), conferido numa C320WS em
30/12/2026.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import ssl
import time as clock
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import aiohttp
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from homeassistant.util import dt as dt_util

from .const import LOGIN_LOCKOUT_BACKOFF, RECORDINGS_TTL_PAST, RECORDINGS_TTL_TODAY
from .icsee import (
    REST_SECONDS,
    IcseeBusy as TapoBusy,
    IcseeError as TapoError,
    IcseeLoginError as TapoLoginError,
    IcseePlayback,
    IcseeResting as TapoResting,
    Recording,
)

_LOGGER = logging.getLogger(__name__)

CONTROL_PORT = 443
MEDIA_PORT = 8800
USERNAME = "admin"
TIMEOUT = 12
# Pacotes que a câmera manda antes de esperar a nossa confirmação.
WINDOW = 200
MAX_PART = 4 * 1024 * 1024
MOTION = 2
# Um arquivo só é entregue depois de fechado no cartão.
FRESH_SECONDS = 60
# A sessão acabou, e a câmera diz isso de várias formas: a C320WS responde -40210, "formato
# desconhecido", minutos depois de aceitar o mesmo comando. Entrar de novo resolve todas.
EXPIRED = (-40401, -40210, -40413, -40421, -1, -1001, 1002, 1112, 9999)
# O número de usuário das gravações venceu.
STALE_USER = (-71103, -71105)
# Outro aparelho, como o aplicativo, está vendo gravações: a câmera atende um por vez.
BUSY = (-52405, -52407, -52417, -52435)

_CLIENT = b"--client-stream-boundary--"
_CODECS = {0x1B: "h264", 0x24: "hevc"}
_PTS_WRAP = 2 ** 33 / 90000
_STATUS = re.compile(rb"HTTP/\d(?:\.\d)? (\d{3})")
_FIELD = re.compile(r'(\w+)=(?:"([^"]*)"|([^",\s]+))')
_KEY_UNITS = {"h264": lambda head: head & 31 == 5, "hevc": lambda head: 16 <= head >> 1 & 63 <= 21}
_UNIT = re.compile(b"\x00\x00\x01(.)", re.DOTALL)


def _fields(text: str) -> dict[str, str]:
    return {name: quoted or bare for name, quoted, bare in _FIELD.findall(text)}


def _hex(name: str, text: str) -> str:
    return hashlib.new(name, text.encode()).hexdigest().upper()


def _aes(key: bytes, start: bytes) -> Cipher:
    return Cipher(algorithms.AES(key), modes.CBC(start))


def decrypt(cipher: Cipher, data: bytes) -> bytes:
    worker = cipher.decryptor()
    strip = padding.PKCS7(128).unpadder()
    return strip.update(worker.update(data) + worker.finalize()) + strip.finalize()


def encrypt(cipher: Cipher, data: bytes) -> bytes:
    worker = cipher.encryptor()
    pad = padding.PKCS7(128).padder()
    return worker.update(pad.update(data) + pad.finalize()) + worker.finalize()


def _context() -> ssl.SSLContext:
    # O certificado é da própria câmera, que só fala cifras antigas.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.set_ciphers("ALL:@SECLEVEL=0")
    return context


def official_query(hass, host: str):
    """O `query` da integração oficial da TP-Link para esta câmera, se ela estiver carregada.

    A câmera só mantém uma sessão de comandos: entrar por conta própria derruba a da
    integração oficial, que derruba a nossa ao voltar. O pedido entra na fila dela.
    """
    for entry in hass.config_entries.async_loaded_entries("tplink"):
        coordinator = getattr(getattr(entry, "runtime_data", None), "parent_coordinator", None)
        device = getattr(coordinator, "device", None)
        if getattr(device, "host", None) == host:
            return getattr(getattr(device, "protocol", None), "query", None)
    return None


class Control:
    """A conversa de comandos: entra uma vez e reaproveita a sessão."""

    def __init__(self, host: str, password: str, port: int = CONTROL_PORT) -> None:
        self._base = f"https://{host}:{port}"
        self._host = host
        self._password = password
        self._stok: str | None = None
        self._sequence = 0
        self._nonce = ""
        self._hash = ""
        self._cipher: Cipher | None = None

    async def _post(self, http, path: str, body: dict, sign=None) -> dict:
        text = json.dumps(body)
        async with http.post(
            self._base + path, data=text, headers={**self._headers(), **(sign(text) if sign else {})}
        ) as reply:
            data = await reply.json(content_type=None)
        if not isinstance(data, dict):
            raise TapoError("resposta ilegível")
        return data

    def _headers(self) -> dict:
        return {
            "Referer": self._base, "Accept": "application/json", "requestByApp": "true",
            "User-Agent": "Tapo CameraClient Android", "Content-Type": "application/json; charset=UTF-8",
        }

    async def _login(self, http) -> None:
        self._stok = None
        mine = os.urandom(8).hex().upper()
        ask = {"cnonce": mine, "encrypt_type": "3", "username": USERNAME}
        reply = await self._post(http, "/", {"method": "login", "params": ask})
        data = (reply.get("result") or {}).get("data") or {}
        self._check_lockout(data)
        nonce, confirm = data.get("nonce"), data.get("device_confirm")
        if not nonce or not confirm:
            raise TapoError(f"a câmera usa um modo de acesso ainda não suportado (código {reply.get('error_code')})")
        # A câmera prova que conhece a senha antes de recebermos o pedido dela: uma senha errada
        # é descoberta aqui, sem gastar tentativa.
        for name in ("sha256", "md5"):
            secret = _hex(name, self._password)
            if confirm == _hex("sha256", mine + secret + nonce) + nonce + mine:
                break
        else:
            raise TapoLoginError("a senha da conta TP-Link não confere")
        digest = _hex("sha256", secret + mine + nonce) + mine + nonce
        reply = await self._post(http, "/", {"method": "login", "params": {**ask, "digest_passwd": digest}})
        result = reply.get("result") or {}
        if "stok" not in result or "start_seq" not in result or result.get("user_group", "root") != "root":
            self._check_lockout(result.get("data") or {})
            if reply.get("error_code") in EXPIRED:
                # Outro aparelho entrou entre os dois passos; não é a senha.
                raise TapoError("a câmera estava ocupada com outro acesso; tente de novo")
            raise TapoLoginError(f"a câmera recusou o acesso (código {reply.get('error_code')})")
        base = _hex("sha256", mine + secret + nonce)
        key, start = (
            hashlib.sha256((kind + mine + nonce + base).encode()).digest()[:16] for kind in ("lsk", "ivb")
        )
        self._cipher = _aes(key, start)
        self._nonce, self._hash = mine, secret
        self._sequence = int(result["start_seq"])
        self._stok = result["stok"]

    @staticmethod
    def _check_lockout(data: dict) -> None:
        if int(data.get("sec_left") or 0) > 0:
            raise TapoLoginError(f"a câmera bloqueou o acesso por {data['sec_left']} segundos")

    async def _send(self, http, body: dict) -> dict:
        sealed = {"method": "securePassthrough", "params": {
            "request": base64.b64encode(encrypt(self._cipher, json.dumps(body).encode())).decode()}}
        sequence = str(self._sequence)
        self._sequence += 1

        def sign(text: str) -> dict:
            tag = _hex("sha256", _hex("sha256", self._hash + self._nonce) + text + sequence)
            return {"Seq": sequence, "Tapo_tag": tag}

        reply = await self._post(http, f"/stok={self._stok}/ds", sealed, sign)
        answer = (reply.get("result") or {}).get("response")
        if not answer:
            return reply
        try:
            return json.loads(decrypt(self._cipher, base64.b64decode(answer)))
        except ValueError:
            # Cifrado com a chave de outra sessão: a nossa acabou.
            return {"error_code": EXPIRED[0]}

    async def call(self, method: str, params: dict) -> dict:
        """Um comando de leitura; devolve o resultado, ou `error_code` se a câmera o recusou."""
        body = {"method": "multipleRequest", "params": {"requests": [{"method": method, "params": params}]}}
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=_context()), timeout=aiohttp.ClientTimeout(total=TIMEOUT)
        ) as http:
            for last in (False, True):
                if self._stok is None:
                    await self._login(http)
                reply = await self._send(http, body)
                if reply.get("error_code", 0) not in EXPIRED or last:
                    break
                self._stok = None
        if code := reply.get("error_code", 0):
            raise TapoError(f"a câmera recusou o comando (código {code})")
        return _answer(reply.get("result"))


def _answer(result: dict | None) -> dict:
    """O resultado do único comando pedido, ou o `error_code` dele."""
    answers = (result or {}).get("responses") or []
    if not answers:
        raise TapoError("a câmera não respondeu ao comando")
    if code := answers[0].get("error_code"):
        return {"error_code": code}
    return answers[0].get("result") or {}


@dataclass
class Frame:
    """Um quadro de vídeo, com a hora do relógio interno da câmera, em segundos."""

    data: bytes
    key: bool
    codec: str
    at: float


class TsDemuxer:
    """Tira os quadros de vídeo do MPEG-TS; a câmera manda um quadro por pacote."""

    def __init__(self) -> None:
        self._rest = b""
        self._map: int | None = None
        self._pid: int | None = None
        self._codec = ""
        self._frame: bytearray | None = None

    def feed(self, data: bytes) -> list[Frame]:
        data = self._rest + data
        frames = []
        at = 0
        while len(data) - at >= 188:
            if data[at] != 0x47:
                at = data.find(b"\x47", at + 1)
                if at < 0:
                    at = len(data)
                continue
            packet = data[at:at + 188]
            at += 188
            pid = (packet[1] & 31) << 8 | packet[2]
            begins = bool(packet[1] & 0x40)
            skip = 4 + (1 + packet[4] if packet[3] & 0x20 else 0)
            if not packet[3] & 0x10 or skip >= 188:
                continue
            body = packet[skip:]
            if pid == 0 and begins:
                table = body[1 + body[0]:]
                self._map = (table[10] & 31) << 8 | table[11]
            elif pid == self._map and begins:
                self._read_map(body[1 + body[0]:])
            elif pid == self._pid:
                if begins:
                    frames += self.flush()
                    self._frame = bytearray()
                if self._frame is not None:
                    self._frame += body
        self._rest = data[at:]
        return frames

    def _read_map(self, table: bytes) -> None:
        end = min(3 + ((table[1] & 15) << 8 | table[2]) - 4, len(table) - 4)
        at = 12 + ((table[10] & 15) << 8 | table[11])
        while at + 5 <= end:
            if table[at] in _CODECS:
                self._codec = _CODECS[table[at]]
                self._pid = (table[at + 1] & 31) << 8 | table[at + 2]
                return
            at += 5 + ((table[at + 3] & 15) << 8 | table[at + 4])

    def flush(self) -> list[Frame]:
        """O quadro em montagem, que só termina quando o seguinte começa ou o arquivo acaba."""
        pack, self._frame = self._frame, None
        if not pack or len(pack) < 14 or pack[:3] != b"\x00\x00\x01" or not pack[7] & 0x80:
            return []
        t = pack[9:14]
        at = ((t[0] & 14) << 29 | t[1] << 22 | (t[2] & 254) << 14 | t[3] << 7 | t[4] >> 1) / 90000
        data = bytes(pack[9 + pack[8]:])
        test = _KEY_UNITS[self._codec]
        return [Frame(data, any(test(unit[1][0]) for unit in _UNIT.finditer(data)), self._codec, at)]


class Media:
    """Uma conexão de vídeo, sempre dentro da vez de `TapoCamera.turn`."""

    def __init__(self, camera: TapoCamera) -> None:
        self._camera = camera
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._boundary = b"--device-stream-boundary--"
        self._cipher: Cipher | None = None

    async def __aenter__(self) -> Media:
        camera = self._camera
        camera.check_blocked()
        try:
            async with asyncio.timeout(TIMEOUT):
                # Há câmera que anuncia SHA-256 e só aceita MD5.
                if await self._open(None) == 401 and await self._open("md5") == 401:
                    camera.block()
                    raise TapoLoginError("a câmera recusou a senha da conta TP-Link nas gravações")
        except (TimeoutError, OSError, asyncio.IncompleteReadError) as err:
            await self.__aexit__()
            camera.rest()
            raise TapoError(f"a câmera não respondeu ({type(err).__name__})") from err
        except BaseException:
            await self.__aexit__()
            raise
        return self

    async def __aexit__(self, *_exc) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()

    async def _open(self, forced: str | None) -> int:
        await self.__aexit__()
        camera = self._camera
        self._reader, self._writer = await asyncio.open_connection(camera.host, camera.media_port)
        head = {
            "Content-Type": f"multipart/mixed;boundary={_CLIENT.decode()}",
            "Connection": "keep-alive", "Content-Length": "-1",
        }
        first = b"POST /stream HTTP/1.1"
        self._write(first, head)
        status, reply = await self._answer()
        ask = _fields(reply.get("www-authenticate", ""))
        if status != 401 or "nonce" not in ask or "realm" not in ask:
            raise TapoError(f"a câmera não abriu as gravações (resposta {status})")
        name = forced or ("sha256" if ask.get("encrypt_type") == "3" else "md5")
        secret = _hex(name, camera.password)
        mine = os.urandom(24).hex()

        def md5(text: str) -> str:
            return hashlib.md5(text.encode()).hexdigest()  # noqa: S324 - exigido pelo protocolo

        proof = md5(":".join((
            md5(f"{USERNAME}:{ask['realm']}:{secret}"), ask["nonce"], "00000001", mine, "auth",
            md5("POST:/stream"),
        )))
        head["Authorization"] = (
            f'Digest username="{USERNAME}",realm="{ask["realm"]}",uri="/stream",algorithm=MD5,'
            f'nonce="{ask["nonce"]}",nc=00000001,cnonce="{mine}",qop=auth,'
            f'response="{proof}",opaque="{ask.get("opaque", "")}"'
        )
        self._write(first, head)
        status, reply = await self._answer()
        if status == 401:
            return status
        if status != 200:
            raise TapoError(f"a câmera não abriu as gravações (resposta {status})")
        trade = _fields(reply.get("key-exchange", ""))
        if "nonce" not in trade or trade.get("username", "none") == "none":
            raise TapoError("a câmera está com a criptografia do vídeo desligada")
        self._cipher = _aes(
            hashlib.md5(f"{trade['nonce']}:{secret}".encode()).digest(),  # noqa: S324
            hashlib.md5(f"{trade['username']}:{trade['nonce']}".encode()).digest(),  # noqa: S324
        )
        if found := re.search(r"boundary=([^;\s]+)", reply.get("content-type", "")):
            self._boundary = found[1].encode()
        return status

    def _write(self, first: bytes, head: dict, body: bytes = b"") -> None:
        lines = b"".join(f"{key}: {value}\r\n".encode() for key, value in head.items())
        self._writer.write(first + b"\r\n" + lines + b"\r\n" + body)

    async def _headers(self) -> tuple[bytes, dict]:
        block = await self._reader.readuntil(b"\r\n\r\n")
        pairs = (line.split(":", 1) for line in block.decode(errors="replace").split("\r\n") if ":" in line)
        return block, {key.strip().lower(): value.strip() for key, value in pairs}

    async def _answer(self) -> tuple[int, dict]:
        block, head = await self._headers()
        # Às vezes o corpo do 401 vem grudado: "HTTP ERROR 401HTTP/1.0 200 OK".
        found = _STATUS.search(block)
        return (int(found[1]) if found else 0), head

    async def request(self, params: dict) -> None:
        body = json.dumps({"type": "request", "seq": 1, "params": params}, separators=(",", ":")).encode()
        self._write(b"--" + _CLIENT, {
            "Content-Type": "application/json", "Content-Length": len(body), "X-Data-Window-Size": WINDOW,
        }, body + b"\r\n")
        await self._writer.drain()

    async def read(self) -> tuple[str, bytes]:
        """A próxima parte, já aberta: o tipo e o conteúdo."""
        async with asyncio.timeout(TIMEOUT):
            await self._reader.readuntil(self._boundary)
            _, head = await self._headers()
            size = int(head.get("content-length") or 0)
            if not 0 <= size <= MAX_PART:
                raise TapoError("resposta fora do protocolo")
            data = await self._reader.readexactly(size)
            sequence = int(head.get("x-data-sequence") or 0)
            if sequence and sequence % WINDOW == 0:
                note = b'{"type":"notification","params":{"event_type":"stream_sequence"}}'
                self._write(b"--" + _CLIENT, {
                    "X-Session-Id": head.get("x-session-id", ""), "X-Data-Received": sequence,
                    "Content-Length": len(note),
                }, note)
                await self._writer.drain()
        if head.get("x-if-encrypt") == "1":
            try:
                data = decrypt(self._cipher, data)
            except ValueError as err:
                raise TapoError("não foi possível abrir o vídeo da câmera") from err
        return head.get("content-type", ""), data


@dataclass
class TapoCamera:
    """O cartão de uma câmera, com a lista de cada dia guardada por um tempo."""

    host: str
    password: str = field(repr=False)
    control_port: int = CONTROL_PORT
    media_port: int = MEDIA_PORT
    # Devolve o `query` da integração oficial, quando há uma nesta câmera.
    official: Callable[[], Callable | None] | None = field(default=None, repr=False)
    channel: int = 0
    blocked_until: float = 0
    resting_until: float = 0
    waiting: int = 0
    _user: str | None = field(default=None, repr=False)
    _days: dict[date, tuple[float, list[Recording]]] = field(default_factory=dict, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    _turn: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    # O ao vivo e as gravações saem por portas diferentes, e a câmera aguenta os dois.
    drops_live = False

    def __post_init__(self) -> None:
        self._control = Control(self.host, self.password, self.control_port)

    def check_blocked(self) -> None:
        if clock.monotonic() < self.blocked_until:
            raise TapoLoginError("a câmera recusou o acesso há pouco; nova tentativa em até 5 minutos")
        if clock.monotonic() < self.resting_until:
            raise TapoResting("a câmera parou de responder; tente de novo em meio minuto")

    def rest(self) -> None:
        self.resting_until = clock.monotonic() + REST_SECONDS

    def block(self) -> None:
        self.blocked_until = clock.monotonic() + LOGIN_LOCKOUT_BACKOFF

    @asynccontextmanager
    async def turn(self):
        """A vez de baixar: a câmera entrega uma gravação por vez."""
        self.waiting += 1
        try:
            await self._turn.acquire()
        finally:
            self.waiting -= 1
        try:
            yield
        finally:
            self._turn.release()

    def connect(self) -> Media:
        return Media(self)

    def playback(self, hass, start: datetime, end: datetime, recordings: list[Recording]) -> TapoPlayback:
        return TapoPlayback(hass, self, start, end, recordings)

    async def _call(self, method: str, params: dict) -> dict:
        if query := self.official and self.official():
            request = {"multipleRequest": {"requests": [{"method": method, "params": params}]}}
            try:
                async with asyncio.timeout(2 * TIMEOUT):
                    reply = await query(request)
            except Exception as err:  # noqa: BLE001 - os erros são do python-kasa, que não é dependência
                # Sem tentar por conta própria: duas sessões brigariam pela câmera.
                _LOGGER.debug("%s: %s pela integração oficial: %r", self.host, method, err)
                raise TapoError("a câmera não respondeu à integração da TP-Link; tente de novo") from err
            return _answer(reply.get("multipleRequest"))
        self.check_blocked()
        try:
            return await self._control.call(method, params)
        except TapoLoginError:
            self.block()
            raise
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError) as err:
            raise TapoError(f"a câmera não respondeu ({type(err).__name__})") from err

    async def user(self) -> str:
        if self._user is None:
            reply = await self._call("getUserID", {"system": {"get_user_id": "null"}})
            if "user_id" not in reply:
                raise TapoError(f"a câmera não liberou as gravações (código {reply.get('error_code')})")
            self._user = reply["user_id"]
        return self._user

    def forget_user(self) -> None:
        self._user = None

    async def day(self, day: date, today: date) -> list[Recording]:
        """O que há gravado num dia, na ordem."""
        ttl = RECORDINGS_TTL_PAST if day < today else RECORDINGS_TTL_TODAY
        async with self._lock:
            kept = self._days.get(day)
            if kept and clock.monotonic() - kept[0] < ttl:
                return kept[1]
            found = await self._search(day)
            while len(self._days) >= 14:
                self._days.pop(next(iter(self._days)))
            self._days.pop(day, None)
            self._days[day] = (clock.monotonic(), found)
            return found

    async def _search(self, day: date) -> list[Recording]:
        for last in (False, True):
            reply = await self._call("searchVideoOfDay", {"playback": {"search_video_utility": {
                "channel": 0, "date": day.strftime("%Y%m%d"), "id": await self.user(),
                "start_index": 0, "end_index": 999999999,
            }}})
            code = reply.get("error_code")
            if code not in STALE_USER or last:
                break
            self.forget_user()
        if code:
            raise TapoError(f"a câmera não listou as gravações (código {code})")
        found = []
        closed = clock.time() - FRESH_SECONDS
        for item in (reply.get("playback") or {}).get("search_video_results") or []:
            for rec in item.values():
                first, last_second = int(rec["startTime"]), int(rec["endTime"])
                if first < last_second <= closed:
                    # "vedio_type" é assim mesmo na câmera.
                    kind = rec.get("vedio_type", rec.get("video_type"))
                    found.append(Recording(f"{first}-{last_second}", local(first), local(last_second), kind == MOTION))
        begin = datetime.combine(day, time.min)
        kept = sorted(
            (rec for rec in found if rec.end > begin and rec.start < begin + timedelta(days=1)),
            key=lambda rec: rec.start,
        )
        joints = sum(b.start - a.end <= timedelta(seconds=2) for a, b in zip(kept, kept[1:]))
        _LOGGER.debug("%s em %s: %d arquivos, %d emendados no anterior", self.host, day, len(kept), joints)
        return kept


def local(stamp: float) -> datetime:
    """A hora local, sem fuso, como a linha do tempo a usa."""
    return dt_util.as_local(dt_util.utc_from_timestamp(stamp)).replace(tzinfo=None)


def epoch(moment: datetime) -> int:
    return int(moment.replace(tzinfo=dt_util.get_default_time_zone()).timestamp())


class TapoPlayback(IcseePlayback):
    """Um trecho do cartão de uma Tapo; muda só o jeito de baixar cada arquivo."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        # Por arquivo: a distância entre o relógio do vídeo e o segundo do dia.
        self._clocks: dict[str, float] = {}
        # O último quadro entregue ao player.
        self._sent = float("-inf")

    def _moment(self, second: float) -> datetime:
        return self._midnight + timedelta(seconds=second)

    async def _file(self, conn: Media, rec: Recording, reached: datetime, offset: int):
        self._paused = False
        begin = max(rec.start, min(max(reached, self.start), rec.end - timedelta(seconds=1)))
        await conn.request({"download": {
            "client_id": await self.camera.user(), "channels": [0], "media_type": 0,
            "start_time": str(epoch(begin)), "end_time": str(epoch(rec.end)), "player_id": self.token,
        }, "method": "get"})
        demuxer = TsDemuxer()
        while not self._closed:
            kind, data = await conn.read()
            ended = False
            if kind == "application/json":
                ended = self._ended(data)
                if not ended:
                    continue
                frames = demuxer.flush()
            elif kind == "video/mp2t":
                frames = demuxer.feed(data)
            else:
                continue
            batch = []
            keys = []
            for frame in frames:
                if rec.name not in self._clocks:
                    if not frame.key:
                        continue
                    self._clocks[rec.name] = self._second(begin) - frame.at
                # O relógio do vídeo recomeça do zero a cada 26 horas e meia.
                second = (frame.at + self._clocks[rec.name] - self._second(rec.start) + 60) % _PTS_WRAP
                second += self._second(rec.start) - 60
                # Ao retomar, a câmera repete o grupo de quadros que o player já tem.
                if second < self._sent + 0.001:
                    continue
                if frame.key:
                    stamp = self._moment(second)
                    if stamp >= self.end:
                        ended = True
                        break
                    if self.at is not None and await self._enough():
                        self._paused = ended = True
                        break
                    self.codec = self.codec or frame.codec
                    if frame.codec != self.codec:
                        raise TapoError("o formato do vídeo mudou no meio da gravação")
                    if self.at is None:
                        self.at = second
                    keys.append(stamp)
                batch.append((frame.data, frame.key, self._place(second)))
                self._sent = second
            if batch:
                await self.hass.async_add_executor_job(self._writer.add, self.codec, batch)
            for stamp in keys:
                yield stamp
            if ended:
                return

    def _ended(self, data: bytes) -> bool:
        try:
            note = json.loads(data)
        except ValueError:
            return False
        params = note.get("params") or {}
        code = params.get("error_code")
        if note.get("type") == "response" and code:
            if code in STALE_USER:
                # A próxima tentativa pede outro número.
                self.camera.forget_user()
                raise TapoBusy("a câmera não reconheceu o acesso às gravações; tente de novo")
            if code in BUSY:
                raise TapoBusy("outro aparelho está vendo as gravações desta câmera; feche o aplicativo e tente de novo")
            raise TapoError(f"a câmera não abriu a gravação (código {code})")
        return params.get("event_type") == "stream_status" and params.get("status") == "finished"
