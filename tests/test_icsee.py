"""Gravações das câmeras iCSee contra uma câmera simulada (protocolo de verdade, vídeo de verdade)."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_icsee import FakeCamera, footage  # noqa: E402

from custom_components.intelbras_dvr import icsee  # noqa: E402
from custom_components.intelbras_dvr.playback import PlaybackError  # noqa: E402
from custom_components.intelbras_dvr.spans import joined, merged  # noqa: E402

DAY = date(2026, 1, 10)
TODAY = date(2026, 1, 12)
MIDNIGHT = datetime(2026, 1, 10)


@pytest.fixture(scope="module")
def gops():
    return footage()


@pytest.fixture(autouse=True)
def _rede_e_threads(socket_enabled):
    """Libera a rede local e encerra as threads do teste."""
    yield
    while POOLS:
        POOLS.pop().shutdown()


POOLS: list[ThreadPoolExecutor] = []


class FakeHass:
    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(4)
        POOLS.append(self.pool)

    def async_add_executor_job(self, func, *args):
        return asyncio.get_running_loop().run_in_executor(self.pool, func, *args)

    def async_create_background_task(self, coro, _name):
        return asyncio.create_task(coro)


async def camera_and_fake(gops, password="segredo"):
    fake = FakeCamera(gops, icsee.sofia_hash("segredo"), clock=lambda: datetime(2026, 1, 12, 12))
    port = await fake.start()
    return icsee.IcseeCamera("127.0.0.1", port, "usuario", password), fake


def probe(session) -> tuple[int, list[float]]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
         os.path.join(session.folder, "index.m3u8")], capture_output=True, text=True, check=True)
    assert not out.stderr, out.stderr
    times = [float(line.strip(",")) for line in out.stdout.split()]
    return len(times), times


def decodes(session) -> str:
    return subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(session.folder, "index.m3u8"),
                           "-fps_mode", "passthrough", "-enc_time_base", "1:1000", "-f", "null", "-"],
                          capture_output=True, text=True).stderr


def kind_to_camera(fake) -> None:
    """O que derrubou a câmera de verdade não pode voltar a acontecer."""
    assert (fake.aborted, fake.stalled, fake.together, fake.refused, fake.at_start, fake.reused) == (0, 0, 1, 0, 0, 0)


async def prepare(camera, start, seconds):
    return await icsee.async_prepare(camera, FakeHass(), start, start + timedelta(seconds=seconds), TODAY)


async def finish(session):
    await asyncio.wait_for(session._task, 40)
    assert session.error is None


def test_resumo_da_senha():
    assert icsee.sofia_hash("") == "tlJwpbo6"


async def test_lista_o_dia_inteiro_por_paginas_e_guarda(gops):
    camera, fake = await camera_and_fake(gops)
    found = await camera.day(DAY, TODAY)
    assert len(found) == 138
    assert fake.searches == 3
    assert merged(((r.start, r.end) for r in found), MIDNIGHT, 2) == [
        [at + icsee.HEAD_SECONDS, at + 600] for at in range(0, 86400, 600) if at // 3600 != 3
    ]
    assert sum(r.motion for r in found) == 23
    await asyncio.gather(*(camera.day(DAY, TODAY) for _ in range(5)))
    assert (fake.searches, fake.logins) == (3, 1)


async def test_arquivo_curto_demais_para_abrir_fica_fora(gops, monkeypatch):
    camera, fake = await camera_and_fake(gops)
    name = "/idea0/2026-01-10/001/{0}[M][@1][0].h264"
    files = [
        {"FileName": name.format(f"09.00.{a:02}-09.00.{b:02}"),
         "BeginTime": f"2026-01-10 09:00:{a:02}", "EndTime": f"2026-01-10 09:00:{b:02}"}
        for a, b in ((0, 5), (5, 9), (9, 40))
    ]
    monkeypatch.setattr(fake, "files", lambda *_: files)
    found = await camera.day(DAY, TODAY)
    assert [(r.start.second, r.end.second) for r in found] == [(14, 40)]
    session = await prepare(camera, datetime(2026, 1, 10, 9, 0, 0), 60)
    await session.async_start()
    await finish(session)
    assert session.at == 9 * 3600 + 14
    await session.async_close()
    kind_to_camera(fake)


async def test_dia_sem_gravacao(gops):
    camera, fake = await camera_and_fake(gops)
    assert await camera.day(date(2026, 1, 13), TODAY) == []
    with pytest.raises(PlaybackError):
        await prepare(camera, datetime(2026, 1, 13, 1), 60)


async def test_senha_errada_tenta_uma_vez_so(gops):
    camera, fake = await camera_and_fake(gops, "outra")
    for _ in range(4):
        with pytest.raises(icsee.IcseeLoginError):
            await camera.day(DAY, TODAY)
    assert fake.logins == 1


async def test_camera_fora_do_ar():
    camera = icsee.IcseeCamera("127.0.0.1", 9, "usuario", "x")
    with pytest.raises(icsee.IcseeError):
        await camera.day(DAY, TODAY)


async def test_toca_do_meio_e_passa_de_um_arquivo_ao_outro(gops):
    camera, fake = await camera_and_fake(gops)
    # 01:09:31 até 01:10:31: atravessa a divisa das 01:10.
    session = await prepare(camera, datetime(2026, 1, 10, 1, 9, 31), 60)
    await session.async_start()
    await finish(session)
    assert session.at == 3600 + 9 * 60 + 30
    assert session.codec == "hevc"
    assert len(fake.claims) == 2
    count, times = probe(session)
    assert decodes(session) == ""
    assert times == sorted(times) and times[0] == 0
    # O relógio do vídeo não pode andar mais depressa que o da gravação, e os segundos que a
    # câmera recusa no começo do segundo arquivo somem sem congelar a imagem.
    assert abs(times[-1] - 57) < 1.5
    assert count == pytest.approx(56 * 12.5, abs=30)
    assert max(b - a for a, b in zip(times, times[1:])) < 1.5
    assert not fake.writes
    await session.async_close()
    kind_to_camera(fake)
    assert not os.path.exists(session.folder)


async def test_buraco_na_gravacao_some_do_video(gops):
    camera, fake = await camera_and_fake(gops)
    session = await prepare(camera, datetime(2026, 1, 10, 2, 59, 40), 3600 + 40)
    await session.async_start()
    await finish(session)
    _count, times = probe(session)
    ranges = session._ranges
    assert joined(ranges, 14400) == joined(ranges, 10800) == 10800 - 18 * icsee.HEAD_SECONDS
    assert abs(times[-1] - 35) < 1.5
    await session.async_close()


async def test_conexao_que_cai_retoma_sem_repetir(gops):
    camera, fake = await camera_and_fake(gops)
    fake.drop_after = 8
    session = await prepare(camera, datetime(2026, 1, 10, 5, 1, 0), 60)
    await session.async_start()
    await finish(session)
    assert fake.logins == 3
    assert fake.together == 1
    _count, times = probe(session)
    assert decodes(session) == ""
    assert times == sorted(times)
    assert abs(times[-1] - 60) < 1.5
    # O relógio volta a bater com o da gravação, com no máximo um grupo perdido.
    assert max(b - a for a, b in zip(times, times[1:])) < 4.5
    await session.async_close()


async def test_solta_a_camera_quando_ha_video_de_sobra(gops, monkeypatch):
    monkeypatch.setattr(icsee, "LEAD_SEGMENTS", 6)
    camera, fake = await camera_and_fake(gops)
    fake.pause = 0.05
    session = await prepare(camera, datetime(2026, 1, 10, 6, 1, 0), 60)
    await session.async_start()
    await asyncio.sleep(2)
    # Nada aberto enquanto o player não chega perto.
    assert fake.open == 0 and not session._task.done()
    made = session._made
    assert made <= 12
    for wanted in range(5, 31):
        session.wanted = wanted
        await asyncio.sleep(0.15)
    session.wanted = 99
    await finish(session)
    assert fake.logins > 2
    count, times = probe(session)
    assert decodes(session) == ""
    # As emendas não perdem nem repetem quadros.
    assert count == 60 * 12.5
    assert max(b - a for a, b in zip(times, times[1:])) < 0.2
    assert abs(times[-1] - 60) < 1.5
    await session.async_close()
    kind_to_camera(fake)


async def test_fecha_no_meio_com_educacao(gops):
    camera, fake = await camera_and_fake(gops)
    fake.pause = 0.05
    session = await prepare(camera, datetime(2026, 1, 10, 6, 0, 0), 1800)
    await session.async_start()
    await session.async_close()
    await asyncio.sleep(0.1)
    assert fake.open == 0 and not os.path.exists(session.folder)
    kind_to_camera(fake)


async def test_saltos_em_sequencia(gops):
    camera, fake = await camera_and_fake(gops)
    fake.pause = 0.05
    for minute in range(4):
        session = await prepare(camera, datetime(2026, 1, 10, 6, minute, 0), 1800)
        await session.async_start()
        await session.async_close()
    kind_to_camera(fake)


async def test_dois_ao_mesmo_tempo_se_revezam(gops):
    camera, fake = await camera_and_fake(gops)
    fake.pause = 0.03
    sessions = [await prepare(camera, datetime(2026, 1, 10, hour, 0, 0), 60) for hour in (7, 8)]
    listing = asyncio.create_task(camera.day(date(2026, 1, 11), TODAY))
    await asyncio.gather(*(s.async_start() for s in sessions))
    for session in sessions:
        session.wanted = 99
    assert await listing
    for session in sessions:
        await finish(session)
        assert decodes(session) == ""
        await session.async_close()
    kind_to_camera(fake)


async def test_camera_presa_a_outra_reproducao(gops, monkeypatch):
    camera, fake = await camera_and_fake(gops)
    fake.stuck_until = time.monotonic() + 0.5
    session = await prepare(camera, datetime(2026, 1, 10, 7, 0, 0), 20)
    await session.async_start()
    await finish(session)
    assert session.at == 7 * 3600 + 6 and fake.refused == 1
    await session.async_close()
    monkeypatch.setattr(icsee, "OFFSETS", (0, 0))
    fake.stuck_until = time.monotonic() + 60
    session = await prepare(camera, datetime(2026, 1, 10, 7, 0, 0), 20)
    with pytest.raises(PlaybackError, match="recusou"):
        await session.async_start()


async def test_camera_que_cai_tem_descanso(gops):
    camera, fake = await camera_and_fake(gops)
    await camera.day(DAY, TODAY)
    fake.server.close()
    session = await prepare(camera, datetime(2026, 1, 10, 7, 0, 0), 20)
    with pytest.raises(PlaybackError):
        await session.async_start()
    session = await prepare(camera, datetime(2026, 1, 10, 7, 0, 0), 20)
    with pytest.raises(PlaybackError, match="meio minuto"):
        await session.async_start()


def test_entidade_que_nao_e_icsee(monkeypatch):
    registry = SimpleNamespace(async_get=lambda _id: SimpleNamespace(config_entry_id="e"))
    monkeypatch.setattr(icsee.er, "async_get", lambda _hass: registry)
    entry = SimpleNamespace(domain="outra", entry_id="e", data={}, options={})
    hass = SimpleNamespace(data={}, config_entries=SimpleNamespace(async_get_entry=lambda _id: entry))
    allowed = SimpleNamespace(permissions=SimpleNamespace(check_entity=lambda *_: True))
    with pytest.raises(icsee.IcseeError):
        icsee.camera_for(hass, allowed, "camera.x")
    entry.domain = "icsee_ptz"
    entry.data = {"host": "h", "port": 34567, "username": "usuario", "password": "a"}
    first = icsee.camera_for(hass, allowed, "camera.x")
    assert icsee.camera_for(hass, allowed, "camera.x") is first
    # Senha trocada no Home Assistant: a pausa por acesso recusado não vale para a nova.
    entry.data = {**entry.data, "password": "b"}
    assert icsee.camera_for(hass, allowed, "camera.x") is not first
    denied = SimpleNamespace(permissions=SimpleNamespace(check_entity=lambda *_: False))
    with pytest.raises(icsee.Unauthorized):
        icsee.camera_for(hass, denied, "camera.x")


async def test_larga_o_ao_vivo_antes_da_gravacao(monkeypatch):
    monkeypatch.setattr(icsee, "LIVE_REST", 0)
    monkeypatch.setattr(icsee, "LIVE_SECONDS", 0.05)
    stopped = []

    class Stream:
        def __init__(self, name, watched=True, slow=False):
            self.name, self.watched, self.slow = name, watched, slow

        def outputs(self):
            return {"hls": 1} if self.watched else {}

        async def stop(self):
            stopped.append(self.name)
            await asyncio.sleep(0.3 if self.slow else 0)

    entities = {
        "camera.a": SimpleNamespace(stream=Stream("a")),
        "camera.b": SimpleNamespace(stream=Stream("b", slow=True)),
        "camera.c": SimpleNamespace(stream=Stream("c", watched=False)),
        "camera.d": SimpleNamespace(stream=None),
    }
    entries = [SimpleNamespace(entity_id=k, domain=k.split(".")[0]) for k in (*entities, "switch.x")]
    registry = SimpleNamespace(async_get=lambda _id: SimpleNamespace(config_entry_id="e"))
    monkeypatch.setattr(icsee.er, "async_get", lambda _hass: registry)
    monkeypatch.setattr(icsee.er, "async_entries_for_config_entry", lambda *_: entries)
    state = SimpleNamespace(state="idle")
    hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda _id: state), async_create_task=asyncio.create_task,
        data={"camera": SimpleNamespace(get_entity=entities.get)},
    )
    began = time.monotonic()
    await icsee.async_release_live(hass, "camera.a")
    assert sorted(stopped) == ["a", "b"] and time.monotonic() - began < 0.25
    state.state = "unavailable"
    with pytest.raises(icsee.IcseeError, match="fora do ar"):
        await icsee.async_release_live(hass, "camera.a")
    await asyncio.sleep(0.3)  # a parada lenta termina sozinha
