"""Cada canal do DVR tem uma versão leve, oculta, para o painel em baixa qualidade."""
from __future__ import annotations

from types import SimpleNamespace

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.intelbras_dvr.camera import async_setup_entry
from custom_components.intelbras_dvr.const import (
    CONF_CHANNELS,
    CONF_RTSP_SUBTYPE,
    DATA_COORDINATOR,
    DOMAIN,
)


async def test_versao_leve_de_cada_canal(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "10.0.50.2", "username": "u", "password": "p"},
        options={CONF_CHANNELS: 2, CONF_RTSP_SUBTYPE: 0},
    )
    hass.data[DOMAIN] = {
        entry.entry_id: {DATA_COORDINATOR: SimpleNamespace(mac=None), "client": None}
    }
    found = []
    await async_setup_entry(hass, entry, found.extend)

    assert len({camera.unique_id for camera in found}) == 4
    high, light = found[:2], found[2:]
    assert [c.unique_id for c in high] == [f"{entry.entry_id}_ch1", f"{entry.entry_id}_ch2"]
    assert all(c.entity_registry_visible_default for c in high)
    assert not any(c.entity_registry_visible_default for c in light)
    for channel, (one, other) in enumerate(zip(high, light), 1):
        assert (await one.stream_source()).endswith(f"channel={channel}&subtype=0")
        assert (await other.stream_source()).endswith(f"channel={channel}&subtype=1")
