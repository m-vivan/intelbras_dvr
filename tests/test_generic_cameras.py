"""The sync only touches generic cameras that are the DVR's."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.intelbras_dvr.apply_helper import apply_credentials
from custom_components.intelbras_dvr.const import DOMAIN
from custom_components.intelbras_dvr.coordinator import IntelbrasCoordinator
from custom_components.intelbras_dvr.dvr import IntelbrasClient, ProbeResult

DVR = "10.0.50.2"
MOVED = "10.0.50.77"
MAC = "aa:bb:cc:dd:ee:ff"
LOGIN = {"username": "dvr-user", "password": "dvr-pass"}
OTHER = {"username": "other-user", "password": "other-pass"}
STILL = "http://{}/cgi-bin/snapshot.cgi?channel=1"
STREAM = "rtsp://{}:554/cam/realmonitor?channel=1&subtype=1"


def _camera(hass: HomeAssistant, disabled_by=None, **options) -> MockConfigEntry:
    entry = MockConfigEntry(domain="generic", options=options, disabled_by=disabled_by)
    entry.add_to_hass(hass)
    return entry


def _dvr(hass: HomeAssistant, host: str = DVR, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, data={"host": host, "mac": MAC, **LOGIN}, options=options
    )
    entry.add_to_hass(hass)
    return entry


async def _tick(hass: HomeAssistant, dvr: MockConfigEntry, found: str = DVR) -> list[str]:
    """One coordinator update; answers the generic entries it reloaded."""
    client = IntelbrasClient(dvr.data["host"], **LOGIN)
    with (
        patch("custom_components.intelbras_dvr.coordinator.find_ip_by_mac", return_value=found),
        patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload,
    ):
        await IntelbrasCoordinator(hass, dvr, client)._async_update_data()
        await hass.async_block_till_done()
    return [call.args[0] for call in reload.call_args_list if call.args[0] != dvr.entry_id]


@pytest.mark.parametrize(
    "options",
    [
        pytest.param({"stream_source": "rtsp://10.0.0.2:8554/voortuin", **OTHER}, id="go2rtc"),
        pytest.param({"stream_source": "rtsp://10.0.0.2:8554/voortuin"}, id="go2rtc-no-login"),
        pytest.param(
            {"stream_source": "rtsp://user:p@10.0.0.2:554/cam/realmonitor?channel=1"},
            id="same-brand-camera",
        ),
        pytest.param({"still_image_url": STILL.format("10.0.0.2"), **OTHER}, id="other-dvr"),
        pytest.param({"stream_source": f"rtsp://{DVR}:8554/voortuin", **OTHER}, id="other-port"),
        pytest.param({"stream_source": f"rtsp://{DVR}2/cam", **OTHER}, id="longer-address"),
        pytest.param(
            {"still_image_url": f"http://10.0.0.2:1984/api/frame.jpeg?src=rtsp://x@{DVR}/cam"},
            id="address-in-the-query",
        ),
    ],
)
@pytest.mark.parametrize("found", [DVR, MOVED])
async def test_other_cameras_are_left_alone(hass: HomeAssistant, options, found) -> None:
    camera = _camera(hass, **options)
    assert await _tick(hass, _dvr(hass), found) == []
    assert dict(camera.options) == options


async def test_dvr_cameras_follow_the_new_address(hass: HomeAssistant) -> None:
    dvr = _dvr(hass)
    camera = _camera(
        hass, still_image_url=STILL.format(DVR), stream_source=STREAM.format(DVR), **LOGIN
    )
    assert await _tick(hass, dvr, MOVED) == [camera.entry_id]
    assert dvr.data["host"] == MOVED
    assert dict(camera.options) == {
        "still_image_url": STILL.format(MOVED),
        "stream_source": STREAM.format(MOVED),
        **LOGIN,
    }
    assert await _tick(hass, dvr, MOVED) == []


async def test_custom_ports_are_the_dvrs(hass: HomeAssistant) -> None:
    camera = _camera(hass, stream_source=f"rtsp://{DVR}:5554/cam", still_image_url=f"http://{DVR}:81/x")
    await _tick(hass, _dvr(hass, rtsp_port=5554, http_port=81), MOVED)
    assert dict(camera.options) == {
        "stream_source": f"rtsp://{MOVED}:5554/cam",
        "still_image_url": f"http://{MOVED}:81/x",
        **LOGIN,
    }


async def test_login_in_the_url_moves_to_the_fields(hass: HomeAssistant) -> None:
    camera = _camera(hass, stream_source=f"rtsp://old:p@ss@{DVR}:554/cam")
    await _tick(hass, _dvr(hass))
    assert dict(camera.options) == {"stream_source": f"rtsp://{DVR}:554/cam", **LOGIN}


async def test_login_is_not_written_when_another_device_would_get_it(hass: HomeAssistant) -> None:
    camera = _camera(
        hass, still_image_url=STILL.format(DVR), stream_source="rtsp://10.0.0.2:8554/x", **OTHER
    )
    await _tick(hass, _dvr(hass), MOVED)
    assert dict(camera.options) == {
        "still_image_url": STILL.format(MOVED),
        "stream_source": "rtsp://10.0.0.2:8554/x",
        **OTHER,
    }


async def test_a_disabled_camera_stays_disabled(hass: HomeAssistant) -> None:
    camera = _camera(hass, ConfigEntryDisabler.USER, stream_source=STREAM.format(DVR))
    await _tick(hass, _dvr(hass), MOVED)
    assert camera.options["stream_source"] == STREAM.format(MOVED)
    assert camera.disabled_by is ConfigEntryDisabler.USER


async def test_apply_credentials_only_reaches_the_dvrs_cameras(hass: HomeAssistant) -> None:
    dvr = _dvr(hass)
    mine = _camera(hass, stream_source=STREAM.format(DVR), **LOGIN)
    other = _camera(hass, stream_source="rtsp://10.0.0.2:8554/voortuin", **OTHER)
    helper = "custom_components.intelbras_dvr.apply_helper"
    with (
        patch.object(IntelbrasClient, "probe", AsyncMock(return_value=ProbeResult(True, 200, 5000))),
        patch(f"{helper}.discover_mac", return_value=None),
        patch(f"{helper}._write_last_result"),
        patch.object(hass.config_entries, "async_reload", AsyncMock()),
    ):
        outcome = await apply_credentials(hass, MOVED, "new-user", "new-pass", dvr)
        await hass.async_block_till_done()
    assert outcome.generic_updated == 1
    assert dict(mine.options) == {
        "stream_source": STREAM.format(MOVED), "username": "new-user", "password": "new-pass"
    }
    assert dict(other.options) == {"stream_source": "rtsp://10.0.0.2:8554/voortuin", **OTHER}
