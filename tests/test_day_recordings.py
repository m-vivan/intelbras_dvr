"""Listagem de gravações contra um DVR simulado (HTTP real, auth digest).

Rodar na raiz do repositório: python -m pytest tests
Requer homeassistant, pytest e pytest-asyncio.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homeassistant.components.media_source import Unresolvable  # noqa: E402

from custom_components.intelbras_dvr import media_source as ms  # noqa: E402
from custom_components.intelbras_dvr.const import DOMAIN  # noqa: E402
from custom_components.intelbras_dvr.dvr import (  # noqa: E402
    IntelbrasClient,
    RecordingsError,
)

PAST = date(2026, 1, 10)


class FakeDvr:
    """mediaFileFind.cgi com um dia inteiro em blocos de 30 min."""

    def __init__(self) -> None:
        self.finds = 0  # consultas abertas (factory.create)
        self.active = 0
        self.peak = 0
        self.max_active: int | None = None  # acima disso, 401
        self.deny_action: str | None = None
        self.deny_times = 99  # quantas vezes recusar
        self.photos = 0
        self.photos_peak = 0
        self.days: dict[str, str] = {}
        self.sent: set[str] = set()

    async def handle(self, reader, writer) -> None:
        try:
            while (line := await reader.readline()).strip():
                headers = {}
                while (h := (await reader.readline()).strip()):
                    k, v = h.decode().split(":", 1)
                    headers[k.lower()] = v
                status, body = await self.reply(line.decode().split()[1], headers)
                extra = (
                    'WWW-Authenticate: Digest realm="dvr", nonce="n", qop="auth"\r\n'
                    if status == 401
                    else ""
                )
                writer.write(
                    f"HTTP/1.1 {status} X\r\n{extra}"
                    f"Content-Length: {len(body)}\r\n\r\n{body}".encode()
                )
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    async def reply(self, target: str, headers: dict) -> tuple[int, str]:
        if "authorization" not in headers:
            return 401, ""
        if "snapshot" in target:
            self.photos += 1
            self.photos_peak = max(self.photos_peak, self.photos)
            await asyncio.sleep(0.02)
            self.photos -= 1
            if self.deny_action == "snapshot" and self.deny_times > 0:
                self.deny_times -= 1
                return 401, ""
            return 200, "x" * 2000
        q = {k: v[0] for k, v in parse_qs(urlsplit(target).query).items()}
        action, obj = q["action"], q.get("object", "")
        if action == self.deny_action and self.deny_times > 0:
            self.deny_times -= 1
            return 401, ""
        if action == "factory.create":
            if self.max_active is not None and self.active >= self.max_active:
                return 401, ""
            self.finds += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            return 200, f"result={self.finds}\r\n"
        await asyncio.sleep(0.01)
        if action == "findFile":
            self.days[obj] = q["condition.StartTime"][:10]
            return 200, "OK"
        if action == "findNextFile":
            if obj in self.sent:
                return 200, "found=0\r\n"
            self.sent.add(obj)
            day, rows = self.days[obj], ["found=48"]
            for i in range(48):
                a, b = i * 30, i * 30 + 30
                end = f"{b // 60:02d}:{b % 60:02d}:00" if b < 1440 else "23:59:59"
                rows.append(f"items[{i}].StartTime={day} {a // 60:02d}:{a % 60:02d}:00")
                rows.append(f"items[{i}].EndTime={day} {end}")
            return 200, "\r\n".join(rows)
        if action == "destroy":
            self.active -= 1
        return 200, "OK"


@pytest_asyncio.fixture
async def dvr():
    try:  # pytest-homeassistant-custom-component bloqueia até conexões locais
        import pytest_socket
    except ImportError:
        pass
    else:
        pytest_socket.enable_socket()
    fake = FakeDvr()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    fake.client = IntelbrasClient(
        "127.0.0.1", "u", "p", server.sockets[0].getsockname()[1]
    )
    yield fake
    server.close()


@pytest.fixture
def browse(dvr):
    entry = SimpleNamespace(entry_id="E", title="DVR", options={}, data={})
    hass = SimpleNamespace(
        data={DOMAIN: {"E": {"client": dvr.client}}},
        config_entries=SimpleNamespace(
            async_entries=lambda _d: [entry], async_get_entry=lambda _i: entry
        ),
    )
    source = ms.IntelbrasMediaSource(hass)

    async def _browse(identifier: str):
        item = SimpleNamespace(identifier=identifier)
        return (await source.async_browse_media(item)).children

    return _browse


def _hours(channel: int, day: str = "20260110") -> list[str]:
    return [f"HOUR|E|{channel}|{day}|{h:02d}" for h in range(24)]


async def test_linha_do_tempo_faz_uma_consulta_por_dia(dvr, browse):
    dvr.max_active = 2
    assert len(await browse("FILES|E|3|20260110")) == 24
    hours = await asyncio.gather(*(browse(i) for i in _hours(3)))
    assert [len(h) for h in hours] == [12] * 24
    assert hours[12][0].title == "12:00 – 12:05"
    assert hours[12][0].identifier == "PLAY|E|3|20260110120000|20260110120500"
    assert dvr.finds == 1


async def test_uma_consulta_por_vez_sem_misturar_canal_ou_dia(dvr, browse):
    dvr.max_active = 1
    ids = [f"FILES|E|{c}|202601{d}" for c in (1, 2, 3, 4) for d in (10, 11)]
    assert [len(r) for r in await asyncio.gather(*map(browse, ids))] == [24] * 8
    assert (dvr.finds, dvr.peak) == (8, 1)
    rec = (await dvr.client.day_recordings(1, date(2026, 1, 11), 600))[0]
    assert rec.start.date() == date(2026, 1, 11)


async def test_validade_vencida_consulta_de_novo(dvr):
    await dvr.client.day_recordings(1, PAST, 600)
    await dvr.client.day_recordings(1, PAST, 600)
    assert dvr.finds == 1
    await dvr.client.day_recordings(1, PAST, 0)
    assert dvr.finds == 2


async def test_dia_atual_vale_menos_que_dia_encerrado(dvr, browse, monkeypatch):
    used = []

    async def spy(_channel, _day, max_age):
        used.append(max_age)
        return []

    monkeypatch.setattr(dvr.client, "day_recordings", spy)
    today = ms.dt_util.now().date()
    for day in (today, today - timedelta(days=1)):
        await browse(f"FILES|E|1|{day:%Y%m%d}")
    assert used == [ms.RECORDINGS_TTL_TODAY, ms.RECORDINGS_TTL_PAST]


@pytest.mark.parametrize("step", ["factory.create", "findFile", "findNextFile"])
async def test_401_avisa_pausa_e_nao_fica_guardado(dvr, browse, step):
    dvr.deny_action = step
    with pytest.raises(Unresolvable):
        await browse("FILES|E|1|20260110")
    dvr.deny_action = None
    finds = dvr.finds
    with pytest.raises(RecordingsError, match="recusou"):
        await dvr.client.day_recordings(1, PAST, 600)
    assert dvr.finds == finds  # nada foi enviado durante a pausa
    dvr.client._lockout_until = 0.0
    assert len(await browse("FILES|E|1|20260110")) == 24


async def test_cancelar_um_pedido_nao_trava_os_outros(dvr):
    task = asyncio.create_task(dvr.client.day_recordings(1, PAST, 600))
    await asyncio.sleep(0.005)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    recs = await asyncio.wait_for(dvr.client.day_recordings(1, PAST, 600), 5)
    assert len(recs) == 48


async def test_401_solto_nao_pausa_as_consultas(dvr, monkeypatch):
    monkeypatch.setattr("custom_components.intelbras_dvr.dvr.REFUSED_RETRY_SECONDS", 0.01)
    dvr.deny_action, dvr.deny_times = "snapshot", 1
    assert all(await asyncio.gather(*(dvr.client.snapshot(c) for c in (1, 2, 3, 4))))
    assert dvr.photos_peak == 1
    dvr.deny_action, dvr.deny_times = "factory.create", 1
    assert await dvr.client.day_recordings(1, PAST, 600)


async def test_401_repetido_pausa_e_diz_por_quanto_tempo(dvr, monkeypatch):
    monkeypatch.setattr("custom_components.intelbras_dvr.dvr.REFUSED_RETRY_SECONDS", 0.01)
    dvr.deny_action = "snapshot"
    assert not any(await asyncio.gather(*(dvr.client.snapshot(c) for c in (1, 2, 3, 4))))
    assert dvr.deny_times == 97
    with pytest.raises(RecordingsError, match="em até 5 min"):
        await dvr.client.day_recordings(1, PAST, 600)
