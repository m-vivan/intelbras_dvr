"""Cliente HTTP + descoberta de MAC para o DVR Intelbras/Dahua."""
from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import date, datetime, time as day_time
from collections.abc import Iterable
from typing import Optional

import httpx

from .const import (
    DEFAULT_HTTP_PORT,
    EVENTMANAGER_CGI,
    DEFAULT_RTSP_PORT,
    LOGIN_LOCKOUT_BACKOFF,
    REFUSED_RETRY_SECONDS,
    MEDIAFILEFIND_CGI,
    RTSP_PLAYBACK_PATH,
    SNAPSHOT_CGI,
)
from .rpc import RpcError, RpcRefused, RpcSession

_LOGGER = logging.getLogger(__name__)

# porta discard: o datagrama é descartado, mas o kernel resolve o ARP
_ARP_PRIME_PORT = 9

# linhas "items[N].Campo=valor" (ou "items[N].Campo[i]=valor") do findNextFile
_ITEM_RE = re.compile(r"^items\[(\d+)\]\.([A-Za-z]+)(?:\[\d+\])?=(.*)$")

# linhas de cabeçalho do stream do eventManager:
# Code=VideoMotion;action=Start;index=2;data={...}
_EVENT_RE = re.compile(
    r"Code=(?P<code>\w+);action=(?P<action>\w+);index=(?P<index>\d+)"
)
_FIND_TIME_FMT = "%Y-%m-%d %H:%M:%S"
_PLAYBACK_TIME_FMT = "%Y_%m_%d_%H_%M_%S"
_FIND_PAGE_SIZE = 100
_FIND_MAX_PAGES = 50
# Days kept in memory: two weeks of four channels.
_MAX_CACHED_DAYS = 56
_SMD_HUMAN = "smdTypeHuman"


class RecordingsError(Exception):
    """Falha na consulta de gravações do DVR."""


class EventStreamError(Exception):
    """Falha ao abrir/manter o stream de eventos do DVR."""


@dataclass
class DvrEvent:
    """Um evento reportado pelo eventManager."""

    code: str
    channel: int  # 1-based, já convertido do index 0-based do DVR
    active: bool  # True em Start, False em Stop


@dataclass
class ProbeResult:
    """Resultado de validação de login."""

    ok: bool
    http_code: int
    size: int
    error: Optional[str] = None


@dataclass
class Recording:
    """Um segmento de gravação reportado pelo mediaFileFind."""

    channel: int  # como reportado pelo DVR (pode ser 0-based)
    start: datetime  # naive, horário local do DVR
    end: datetime
    file_path: str = ""
    length: int = 0  # bytes
    rec_type: str = "dav"
    flags: list[str] = field(default_factory=list)


class IntelbrasClient:
    """Wrapper sobre httpx com auth digest e helpers de MAC."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        http_port: int = DEFAULT_HTTP_PORT,
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        self.http_port = http_port
        self._lockout_until = 0.0
        # (canal, dia) -> (instante da consulta, gravações)
        self._day_cache: dict[tuple[int, date], tuple[float, list[Recording]]] = {}
        # Uma consulta por vez (gravações ou pessoas): o DVR responde 401 a muitas juntas.
        self._query_lock = asyncio.Lock()
        # O painel pede as fotos de todas as câmeras juntas; ao DVR vai uma por vez.
        self._photo_lock = asyncio.Lock()

    @property
    def base(self) -> str:
        if self.http_port and self.http_port != DEFAULT_HTTP_PORT:
            return f"http://{self.host}:{self.http_port}"
        return f"http://{self.host}"

    async def probe(self, channel: int = 1, timeout: float = 12.0) -> ProbeResult:
        """Tenta uma snapshot e devolve resultado estruturado."""
        loop = asyncio.get_running_loop()
        now = loop.time()
        if now < self._lockout_until:
            return ProbeResult(False, 0, 0, error="lockout local ativo")
        url = self.base + SNAPSHOT_CGI.format(channel=channel)
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                auth=httpx.DigestAuth(self.username, self.password),
                verify=False,  # HTTP puro; evita carga bloqueante do bundle TLS no loop
            ) as cli:
                resp = await cli.get(url)
        except (httpx.TimeoutException, httpx.ConnectError) as ex:
            return ProbeResult(False, 0, 0, error=f"conexão: {ex}")
        except Exception as ex:  # noqa: BLE001
            return ProbeResult(False, 0, 0, error=f"erro: {ex}")

        size = len(resp.content)
        if resp.status_code == 401:
            # bloqueio provável: ativa backoff
            self._lockout_until = now + LOGIN_LOCKOUT_BACKOFF
            return ProbeResult(False, 401, size, error="401 (credencial ou banimento)")
        if resp.status_code != 200:
            return ProbeResult(False, resp.status_code, size, error=f"HTTP {resp.status_code}")
        if size < 1000:
            return ProbeResult(False, 200, size, error=f"snapshot vazio ({size}B)")
        # reset backoff em sucesso
        self._lockout_until = 0.0
        return ProbeResult(True, 200, size)

    async def stream_events(self, codes: list[str], timeout: float = 10.0):
        """Async generator de DvrEvent a partir do eventManager (multipart, push).

        Abre uma conexão de longa duração; cada cabeçalho recebido vira um
        DvrEvent. Levanta EventStreamError se a conexão falhar ou for
        encerrada pelo DVR — quem chama decide o backoff.
        """
        loop = asyncio.get_running_loop()
        if loop.time() < self._lockout_until:
            raise EventStreamError("lockout local ativo")

        url = self.base + EVENTMANAGER_CGI.format(codes=",".join(codes))
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, read=None),
                auth=httpx.DigestAuth(self.username, self.password),
                verify=False,
            ) as cli:
                async with cli.stream("GET", url) as resp:
                    if resp.status_code == 401:
                        self._lockout_until = loop.time() + LOGIN_LOCKOUT_BACKOFF
                        raise EventStreamError("401 (credencial ou banimento)")
                    if resp.status_code != 200:
                        raise EventStreamError(f"HTTP {resp.status_code}")
                    self._lockout_until = 0.0
                    async for line in resp.aiter_lines():
                        match = _EVENT_RE.search(line)
                        if match is None:
                            continue
                        yield DvrEvent(
                            code=match["code"],
                            channel=int(match["index"]) + 1,
                            active=match["action"] == "Start",
                        )
        except EventStreamError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as ex:  # noqa: BLE001
            raise EventStreamError(str(ex)) from ex
        raise EventStreamError("stream encerrado pelo DVR")

    async def snapshot(self, channel: int = 1, timeout: float = 12.0) -> Optional[bytes]:
        """Devolve bytes do JPEG, ou None."""
        async with self._photo_lock:
            return await self._snapshot(channel, timeout)

    async def _get(self, cli: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
        """GET que confirma um 401 antes de quem chama pausar todas as consultas."""
        resp = await cli.get(url, **kwargs)
        if resp.status_code == 401:
            await asyncio.sleep(REFUSED_RETRY_SECONDS)
            # Autenticação nova: com a antiga o httpx tentaria a senha duas vezes.
            auth = httpx.DigestAuth(self.username, self.password)
            resp = await cli.get(url, auth=auth, **kwargs)
        return resp

    async def _snapshot(self, channel: int, timeout: float) -> Optional[bytes]:
        loop = asyncio.get_running_loop()
        if loop.time() < self._lockout_until:
            return None
        url = self.base + SNAPSHOT_CGI.format(channel=channel)
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                auth=httpx.DigestAuth(self.username, self.password),
                verify=False,  # HTTP puro; evita carga bloqueante do bundle TLS no loop
            ) as cli:
                resp = await self._get(cli, url)
            if resp.status_code == 200 and len(resp.content) >= 1000:
                return resp.content
            if resp.status_code == 401:
                self._lockout_until = loop.time() + LOGIN_LOCKOUT_BACKOFF
                _LOGGER.warning("DVR %s 401 — pausando %ss", self.host, LOGIN_LOCKOUT_BACKOFF)
        except Exception as ex:  # noqa: BLE001
            _LOGGER.debug("snapshot %s falhou: %s", self.host, ex)
        return None

    async def day_recordings(
        self, channel: int, day: date, max_age: float
    ) -> list[Recording]:
        """Gravações de um dia, reaproveitando a última consulta por `max_age` s.

        A linha do tempo pede o mesmo dia várias vezes, em paralelo; só o
        primeiro pedido vai ao DVR. Falhas não são guardadas.
        """
        loop = asyncio.get_running_loop()
        key = (channel, day)
        async with self._query_lock:
            cached = self._day_cache.get(key)
            if cached is not None and loop.time() - cached[0] < max_age:
                return cached[1]
            recordings = await self.find_recordings(
                channel,
                datetime.combine(day, day_time.min),
                datetime.combine(day, day_time.max.replace(microsecond=0)),
            )
            self._day_cache.pop(key, None)
            while len(self._day_cache) >= _MAX_CACHED_DAYS:
                self._day_cache.pop(next(iter(self._day_cache)))
            self._day_cache[key] = (loop.time(), recordings)
            return recordings

    async def find_recordings(
        self,
        channel: int,
        start: datetime,
        end: datetime,
        timeout: float = 30.0,
    ) -> list[Recording]:
        """Lista gravações via mediaFileFind (create→findFile→findNextFile→close/destroy).

        `channel` é 1-based (mesma convenção do snapshot/RTSP); o DVR pode
        reportar items[].Channel 0-based, então o valor reportado não é usado
        para identificar o canal.
        """
        loop = asyncio.get_running_loop()
        if loop.time() < self._lockout_until:
            # lista vazia aqui pareceria "sem gravações"
            minutes = max(1, round((self._lockout_until - loop.time()) / 60))
            raise RecordingsError(f"o DVR recusou o acesso; nova tentativa em até {minutes} min")
        url = self.base + MEDIAFILEFIND_CGI
        recordings: list[Recording] = []
        async with httpx.AsyncClient(
            timeout=timeout,
            auth=httpx.DigestAuth(self.username, self.password),
            verify=False,  # HTTP puro; evita carga bloqueante do bundle TLS no loop
        ) as cli:
            resp = await self._get(cli, url, params={"action": "factory.create"})
            self._raise_on_401(resp, "factory.create")
            if resp.status_code != 200 or "=" not in resp.text:
                raise RecordingsError(
                    f"factory.create falhou: HTTP {resp.status_code} {resp.text[:80]!r}"
                )
            object_id = resp.text.strip().split("=", 1)[1].strip()
            try:
                # query montada à mão: o firmware exige espaço como %20 e o
                # httpx codificaria como "+", o que faz o DVR ignorar o filtro
                start_q = urllib.parse.quote(start.strftime(_FIND_TIME_FMT), safe=":")
                end_q = urllib.parse.quote(end.strftime(_FIND_TIME_FMT), safe=":")
                resp = await self._get(cli, 
                    f"{url}?action=findFile&object={object_id}"
                    f"&condition.Channel={channel}"
                    f"&condition.StartTime={start_q}"
                    f"&condition.EndTime={end_q}"
                    f"&condition.Types%5B0%5D=dav"
                )
                self._raise_on_401(resp, "findFile")
                # firmwares respondem "Error" quando não há resultados: não é falha
                if "OK" not in resp.text:
                    return []
                for _ in range(_FIND_MAX_PAGES):
                    resp = await self._get(cli, 
                        url,
                        params={
                            "action": "findNextFile",
                            "object": object_id,
                            "count": _FIND_PAGE_SIZE,
                        },
                    )
                    self._raise_on_401(resp, "findNextFile")
                    found, page = self._parse_find_page(resp.text)
                    recordings.extend(page)
                    if found < _FIND_PAGE_SIZE:
                        break
                else:
                    _LOGGER.warning(
                        "DVR %s não terminou a lista de gravações do canal %s; usando as primeiras %s",
                        self.host, channel, len(recordings),
                    )
            finally:
                for action in ("close", "destroy"):
                    try:
                        await cli.get(url, params={"action": action, "object": object_id})
                    except Exception:  # noqa: BLE001
                        pass
        recordings.sort(key=lambda r: r.start)
        return recordings

    def _raise_on_401(self, resp: httpx.Response, step: str) -> None:
        """Pausa as consultas e levanta erro se o DVR recusou o acesso."""
        if resp.status_code != 401:
            return
        loop = asyncio.get_running_loop()
        self._lockout_until = loop.time() + LOGIN_LOCKOUT_BACKOFF
        _LOGGER.warning("DVR %s 401 no %s — pausando %ss", self.host, step, LOGIN_LOCKOUT_BACKOFF)
        raise RecordingsError("o DVR recusou o acesso; nova tentativa em até 5 min")

    async def find_people(
        self, channels: Iterable[int], start: datetime, end: datetime
    ) -> tuple[list[tuple[datetime, datetime]], Optional[bool]]:
        """When people passed, from the DVR's own smart detection index.

        Channels are 1-based. The second value says whether the detection is on for any
        of them; None means the DVR has no such detection.
        """
        loop = asyncio.get_running_loop()
        found: list[tuple[datetime, datetime]] = []
        async with self._query_lock:
            if loop.time() < self._lockout_until:
                raise RecordingsError("DVR login paused after a refusal")
            try:
                async with RpcSession(self.base, self.username, self.password) as rpc:
                    enabled = await self._people_enabled(rpc, channels)
                    if enabled is None:
                        return [], None
                    for channel in channels:
                        found.extend(await self._find_people(rpc, channel, start, end))
            except RpcRefused as err:
                self._lockout_until = loop.time() + LOGIN_LOCKOUT_BACKOFF
                raise RecordingsError(str(err)) from err
            except RpcError as err:
                raise RecordingsError(str(err)) from err
        return sorted(found), enabled

    @staticmethod
    async def _people_enabled(rpc: RpcSession, channels: Iterable[int]) -> Optional[bool]:
        answer = await rpc.call("configManager.getConfig", {"name": "SmartMotionDetect"})
        table = (answer.get("params") or {}).get("table")
        if not answer.get("result") or not isinstance(table, list) or not table:
            return None
        return any(
            table[channel - 1].get("Enable")
            and (table[channel - 1].get("ObjectTypes") or {}).get("Human")
            for channel in channels
            if channel <= len(table) and isinstance(table[channel - 1], dict)
        )

    @staticmethod
    async def _find_people(
        rpc: RpcSession, channel: int, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]:
        finder = (await rpc.call("mediaFileFind.factory.create")).get("result")
        if not finder:
            return []
        found: list[tuple[datetime, datetime]] = []
        try:
            condition = {
                "Channel": channel - 1,
                "StartTime": start.strftime(_FIND_TIME_FMT),
                "EndTime": end.strftime(_FIND_TIME_FMT),
                "Types": ["dav"],
                "DB": {"SMDRecordFilter": {"SmdType": [_SMD_HUMAN]}},
            }
            # An error here is how the DVR says that nobody passed.
            if not (await rpc.call("mediaFileFind.findFile", {"condition": condition}, finder)).get("result"):
                return []
            for _ in range(_FIND_MAX_PAGES):
                page = await rpc.call("mediaFileFind.findNextFile", {"count": _FIND_PAGE_SIZE}, finder)
                infos = (page.get("params") or {}).get("infos") or []
                for info in infos:
                    # A firmware that ignores the filter answers with every recording of the day.
                    if not (info.get("Summary") or {}).get("SMDRecordFilter"):
                        continue
                    try:
                        found.append(
                            (
                                datetime.strptime(info["StartTime"], _FIND_TIME_FMT),
                                datetime.strptime(info["EndTime"], _FIND_TIME_FMT),
                            )
                        )
                    except (KeyError, ValueError):
                        continue
                if len(infos) < _FIND_PAGE_SIZE:
                    break
        finally:
            for method in ("mediaFileFind.close", "mediaFileFind.destroy"):
                try:
                    await rpc.call(method, None, finder)
                except RpcError:
                    pass
        return found

    @staticmethod
    def _parse_find_page(text: str) -> tuple[int, list[Recording]]:
        """Converte a resposta key=value do findNextFile em Recordings."""
        found = 0
        raw: dict[int, dict[str, str]] = {}
        flags: dict[int, list[str]] = {}
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("found="):
                try:
                    found = int(line.split("=", 1)[1])
                except ValueError:
                    found = 0
                continue
            m = _ITEM_RE.match(line)
            if not m:
                continue
            idx, key, value = int(m.group(1)), m.group(2), m.group(3)
            if key == "Flags":
                flags.setdefault(idx, []).append(value)
            else:
                raw.setdefault(idx, {})[key] = value
        recordings: list[Recording] = []
        for idx, fields in sorted(raw.items()):
            try:
                recordings.append(
                    Recording(
                        channel=int(fields.get("Channel", 0)),
                        start=datetime.strptime(fields["StartTime"], _FIND_TIME_FMT),
                        end=datetime.strptime(fields["EndTime"], _FIND_TIME_FMT),
                        file_path=fields.get("FilePath", ""),
                        length=int(fields.get("Length", 0) or 0),
                        rec_type=fields.get("Type", "dav"),
                        flags=flags.get(idx, []),
                    )
                )
            except (KeyError, ValueError):
                # item malformado: pula sem derrubar a listagem
                continue
        return found, recordings

    def playback_rtsp_url(
        self,
        channel: int,
        start: datetime,
        end: datetime,
        rtsp_port: int = DEFAULT_RTSP_PORT,
    ) -> str:
        """URL RTSP de playback de um intervalo arbitrário."""
        user = urllib.parse.quote(self.username, safe="")
        pwd = urllib.parse.quote(self.password, safe="")
        path = RTSP_PLAYBACK_PATH.format(
            channel=channel,
            start=start.strftime(_PLAYBACK_TIME_FMT),
            end=end.strftime(_PLAYBACK_TIME_FMT),
        )
        return f"rtsp://{user}:{pwd}@{self.host}:{rtsp_port}{path}"


def _arp_table() -> dict[str, str]:
    """Mapa IP -> MAC da tabela ARP local, sem subprocesso."""
    table: dict[str, str] = {}
    try:
        with open("/proc/net/arp", encoding="utf-8") as fh:
            for line in fh.readlines()[1:]:
                parts = line.split()
                # IP HWtype Flags HWaddress Mask Device; flags 0x0 = incompleto
                if len(parts) >= 4 and parts[2] != "0x0":
                    mac = parts[3].lower()
                    if mac != "00:00:00:00:00:00":
                        table[parts[0]] = mac
    except OSError as err:
        _LOGGER.debug("Não foi possível ler /proc/net/arp: %s", err)
    return table


def _arp_prime(targets: Iterable[str], pause: float) -> None:
    """Força a resolução ARP mandando um datagrama UDP para cada alvo.

    Um único socket para a varredura inteira. A versão anterior disparava um
    processo `ping` por host (254 por varredura): quando algum deles não
    terminava no timeout, os filhos ficavam sem reaproveitamento e os
    descritores vazavam até o Home Assistant morrer com EMFILE.
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError as err:
        _LOGGER.debug("ARP prime indisponível: %s", err)
        return
    try:
        sock.setblocking(False)
        for ip in targets:
            try:
                sock.sendto(b"", (ip, _ARP_PRIME_PORT))
            except OSError:
                continue
        time.sleep(pause)
    finally:
        sock.close()


def discover_mac(ip: str) -> Optional[str]:
    """Procura o MAC na tabela ARP local. Requer mesma L2/host network."""
    mac = _arp_table().get(ip)
    if mac:
        return mac
    _arp_prime([ip], pause=0.5)
    return _arp_table().get(ip)


def find_ip_by_mac(mac: str, subnet_prefix: Optional[str] = None) -> Optional[str]:
    """Procura o IP atual de um MAC, varrendo a /24 quando necessário."""
    mac = mac.lower()
    for ip, found in _arp_table().items():
        if found == mac:
            return ip

    if not subnet_prefix:
        return None

    _arp_prime((f"{subnet_prefix}.{i}" for i in range(1, 255)), pause=1.5)
    for ip, found in _arp_table().items():
        if found == mac:
            return ip
    return None
