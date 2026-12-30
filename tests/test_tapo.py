"""Gravações das câmeras Tapo contra uma câmera simulada (protocolo de verdade, vídeo de verdade)."""
from __future__ import annotations

import asyncio
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_tapo import FakeTapo, footage  # noqa: E402
from test_icsee import POOLS, FakeHass, decodes, finish, probe  # noqa: E402

from custom_components.intelbras_dvr import icsee, tapo  # noqa: E402
from custom_components.intelbras_dvr.const import (  # noqa: E402
    CONF_CAMERA, CONF_KIND, DOMAIN, KIND_TAPO, TAPO_CAMERAS,
)
from custom_components.intelbras_dvr.playback import PlaybackError  # noqa: E402

DAY = date(2026, 1, 10)
TODAY = date(2026, 1, 12)


@pytest.fixture(scope="module")
def gops():
    return footage()


@pytest.fixture(autouse=True)
def _rede(socket_enabled):
    yield
    while POOLS:
        POOLS.pop().shutdown()


def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 1, 10, hour, minute, second)


stamp = tapo.epoch
FILES = [(at(9), at(9, 1, 6)), (at(10), at(10, 3)), (at(10, 5), at(10, 6, 6))]


async def pair(gops, password="segredo", **options):
    fake = FakeTapo(gops, "segredo", [(stamp(a), stamp(b)) for a, b in FILES], **options)
    control, media = await fake.start()
    return tapo.TapoCamera("127.0.0.1", password, control, media), fake


async def prepare(camera, start, seconds):
    return await icsee.async_prepare(camera, FakeHass(), start, start + timedelta(seconds=seconds), TODAY)


async def test_lista_o_dia_e_guarda(gops):
    camera, fake = await pair(gops)
    found = await camera.day(DAY, TODAY)
    assert [(r.start, r.end) for r in found] == FILES
    assert all(r.motion for r in found)
    await asyncio.gather(*(camera.day(DAY, TODAY) for _ in range(4)))
    assert (fake.logins, fake.searches) == (1, 1)
    assert await camera.day(date(2026, 1, 11), TODAY) == []
    assert (fake.logins, fake.searches) == (1, 2)
    assert fake.methods == {"getUserID", "searchVideoOfDay"}
    await fake.stop()


async def test_senha_errada_nao_gasta_tentativa(gops):
    camera, fake = await pair(gops, "outra")
    for _ in range(3):
        with pytest.raises(icsee.IcseeLoginError):
            await camera.day(DAY, TODAY)
    assert (fake.wrong, fake.logins) == (0, 0)
    await fake.stop()


@pytest.mark.parametrize("code", [-40401, -40210, -1])
async def test_sessao_e_usuario_vencidos_se_renovam(gops, code):
    camera, fake = await pair(gops)
    fake.expired_code = code
    await camera.day(DAY, TODAY)
    fake.expire()
    fake.user = "12"
    camera._days.clear()
    assert len(await camera.day(DAY, TODAY)) == 3
    assert fake.logins == 2
    await fake.stop()


@pytest.mark.parametrize("media_hash", ["sha256", "md5"])
async def test_toca_do_comeco_ate_o_fim_passando_os_buracos(gops, media_hash):
    camera, fake = await pair(gops, media_hash=media_hash)
    session = await prepare(camera, at(10), 600)
    await session.async_start()
    session.wanted = 999
    await finish(session)
    count, times = probe(session)
    # 3 min e mais 66 s, sem o buraco de 2 min.
    assert count == (180 + 66) * 15
    assert max(b - a for a, b in zip(times, times[1:])) < 0.2
    assert times[-1] - times[0] == pytest.approx(246, abs=0.2)
    assert decodes(session) == ""
    assert (session.codec, session.at) == ("h264", 10 * 3600)
    assert fake.downloads[0] == (stamp(at(10)), stamp(at(10, 3)))
    assert fake.together == 1
    await session.async_close()
    await fake.stop()


async def test_abre_no_meio(gops):
    camera, fake = await pair(gops)
    session = await prepare(camera, at(10, 1, 30), 20)
    await session.async_start()
    await finish(session)
    assert fake.downloads == [(stamp(at(10, 1, 30)), stamp(at(10, 3)))]
    assert session.at == at(10, 1, 30).hour * 3600 + 90
    assert probe(session)[0] == 20 * 15
    await session.async_close()
    await fake.stop()


async def test_descansa_e_retoma_sem_repetir(gops):
    camera, fake = await pair(gops)
    session = await prepare(camera, at(10), 180)
    await session.async_start()
    for _ in range(100):
        if session._paused:
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.6)
    assert session._paused and fake.open == 0
    session.wanted = 999
    await finish(session)
    count, times = probe(session)
    assert count == 180 * 15
    assert len(set(times)) == count and max(b - a for a, b in zip(times, times[1:])) < 0.2
    assert len(fake.downloads) == 2
    await session.async_close()
    await fake.stop()


async def test_queda_no_meio_retoma(gops, monkeypatch):
    monkeypatch.setattr(icsee, "RETRY_SECONDS", 0.1)
    camera, fake = await pair(gops)
    fake.drop_after = 12
    session = await prepare(camera, at(9), 66)
    await session.async_start()
    session.wanted = 999
    await finish(session)
    assert probe(session)[0] == 66 * 15
    assert decodes(session) == ""
    await session.async_close()
    await fake.stop()


async def test_usa_a_sessao_da_integracao_oficial(gops):
    """Com a integração da TP-Link na câmera, não abre sessão própria, nem quando ela falha."""
    from types import SimpleNamespace

    camera, fake = await pair(gops)
    session = tapo.Control("127.0.0.1", "segredo", camera.control_port)
    fails = []

    async def query(request):
        if fails:
            raise RuntimeError("fora do ar")
        (asked,) = request["multipleRequest"]["requests"]
        result = await session.call(asked["method"], asked["params"])
        return {"multipleRequest": {"responses": [{"error_code": 0, "result": result}]}}

    device = SimpleNamespace(host="127.0.0.1", protocol=SimpleNamespace(query=query))
    entry = SimpleNamespace(runtime_data=SimpleNamespace(parent_coordinator=SimpleNamespace(device=device)))
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_loaded_entries=lambda domain: [entry]))
    assert tapo.official_query(hass, "10.0.0.1") is None
    camera.official = lambda: tapo.official_query(hass, "127.0.0.1")
    playing = await prepare(camera, at(9), 30)
    await playing.async_start()
    await finish(playing)
    assert probe(playing)[0] == 30 * 15
    assert fake.logins == 1 and camera._control._stok is None
    await playing.async_close()
    fails.append(1)
    camera._days.clear()
    with pytest.raises(icsee.IcseeError, match="TP-Link"):
        await camera.day(DAY, TODAY)
    assert fake.logins == 1 and camera._control._stok is None
    await fake.stop()


async def test_usuario_vencido_ao_tocar(gops, monkeypatch):
    monkeypatch.setattr(icsee, "RETRY_SECONDS", 0.1)
    camera, fake = await pair(gops)
    session = await prepare(camera, at(9), 30)
    await camera.user()
    fake.expire()
    fake.expired_code = -40210
    fake.user = "12"
    await session.async_start()
    await finish(session)
    assert probe(session)[0] == 30 * 15
    assert fake.logins == 2
    await session.async_close()
    await fake.stop()


async def test_camera_ocupada_espera_e_depois_explica(gops):
    camera, fake = await pair(gops)
    fake.busy = 1
    session = await prepare(camera, at(9), 30)
    await session.async_start()
    await finish(session)
    await session.async_close()
    fake.busy = 9
    session = await prepare(camera, at(9), 30)
    with pytest.raises(PlaybackError, match="outro aparelho"):
        await session.async_start()
    await fake.stop()


async def test_fora_de_gravacao_e_camera_desligada(gops):
    camera, fake = await pair(gops)
    with pytest.raises(PlaybackError):
        await prepare(camera, at(14), 60)
    await fake.stop()
    camera._days.clear()
    with pytest.raises(PlaybackError, match="não respondeu"):
        await prepare(camera, at(9), 60)


async def test_configuracao(hass, gops, monkeypatch):
    """O menu, a senha errada, a entrada criada, a troca de senha e a saída."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    camera, fake = await pair(gops)
    real = tapo.TapoCamera
    monkeypatch.setattr("custom_components.intelbras_dvr.config_flow.TapoCamera",
                        lambda host, password: real(host, password, camera.control_port, camera.media_port))

    async def nothing(_hass):
        return None

    monkeypatch.setattr("custom_components.intelbras_dvr.async_setup_frontend", nothing)
    MockConfigEntry(domain="outra", data={}).add_to_hass(hass)
    flows = hass.config_entries.flow
    for name in ("ffmpeg", "frontend", "http", "media_source", "panel_custom", "stream", "websocket_api"):
        hass.config.components.add(name)
    step = await flows.async_init(DOMAIN, context={"source": "user"})
    assert step["menu_options"] == ["dvr", "tapo"]
    step = await flows.async_configure(step["flow_id"], {"next_step_id": "tapo"})
    data = {"host": "127.0.0.1", CONF_CAMERA: "camera.tapo", "password": "outra"}
    step = await flows.async_configure(step["flow_id"], data)
    assert step["errors"] == {"base": "tapo_auth"}
    step = await flows.async_configure(step["flow_id"], {**data, "password": "segredo"})
    await hass.async_block_till_done()
    entry = step["result"]
    assert entry.data[CONF_KIND] == KIND_TAPO and entry.state.value == "loaded"
    assert icsee.camera_for(hass, None, "camera.tapo").password == "segredo"
    with pytest.raises(icsee.IcseeError):
        icsee.camera_for(hass, None, "camera.outra")
    assert "segredo" not in repr(hass.data[TAPO_CAMERAS])

    fake.password = "nova"
    options = hass.config_entries.options
    step = await options.async_init(entry.entry_id)
    step = await options.async_configure(step["flow_id"], {"host": "127.0.0.1", "password": "nova"})
    await hass.async_block_till_done()
    assert step["type"].value == "create_entry"
    assert hass.data[TAPO_CAMERAS]["camera.tapo"].password == "nova"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.data[TAPO_CAMERAS] == {}
    await fake.stop()
