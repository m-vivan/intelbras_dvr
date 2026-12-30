"""Serves the cameras panel and the dashboard card."""
from __future__ import annotations

from pathlib import Path

from datetime import datetime, time, timedelta

import voluptuous as vol
from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.loader import async_get_integration

from homeassistant.util import dt as dt_util

from .access import check_channel, may_see
from .const import (
    CONF_CHANNELS,
    DEFAULT_CHANNELS,
    DOMAIN,
    RECORDINGS_TTL_PAST,
    RECORDINGS_TTL_TODAY,
)
from .dvr import RecordingsError
from .icsee import IcseeError, camera_for
from .playback import async_setup_playback, loaded_entry
from .spans import merged

CARD_FILE = "intelbras-dvr-card.js"
PANEL_FILE = "intelbras-dvr-panel.js"
PANEL_URL_PATH = "intelbras-dvr"
FRONTEND_URL = f"/{DOMAIN}/frontend"
READY_FLAG = f"{DOMAIN}_frontend"
# The DVR cuts one visit into many stretches a second or so apart.
PEOPLE_GAP = 30
SIDEBAR_TITLES = {"pt": "Gravações", "es": "Cámaras"}


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Register the card and the sidebar panel, once per Home Assistant run."""
    if hass.data.get(READY_FLAG):
        return
    hass.data[READY_FLAG] = True

    integration = await async_get_integration(hass, DOMAIN)
    # Serving under the version keeps a browser from mixing old and new files.
    base = f"{FRONTEND_URL}/{integration.version}"

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                base, str(Path(__file__).parent / "frontend"), cache_headers=True
            )
        ]
    )
    add_extra_js_url(hass, f"{base}/{CARD_FILE}")

    websocket_api.async_register_command(hass, websocket_recordings)
    websocket_api.async_register_command(hass, websocket_people)
    async_setup_playback(hass)

    language = (hass.config.language or "en").split("-")[0]
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="intelbras-dvr-panel",
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{base}/{PANEL_FILE}",
        sidebar_title=SIDEBAR_TITLES.get(language, "Cameras"),
        sidebar_icon="mdi:cctv",
        require_admin=False,
        embed_iframe=False,
    )


def _asked_day(msg: dict) -> datetime:
    """Midnight of the day asked for, today when none is."""
    if msg.get("day"):
        return datetime.strptime(msg["day"], "%Y-%m-%d")
    return datetime.combine(dt_util.now().date(), time.min)


async def _send_icsee(hass, connection, msg, *, motion: bool) -> None:
    """O dia de uma câmera iCSee: tudo o que há no cartão, ou só o gravado por movimento."""
    today = dt_util.now().date()
    try:
        start = _asked_day(msg)
    except ValueError:
        connection.send_error(msg["id"], "invalid_day", "day must be YYYY-MM-DD")
        return
    try:
        found = await camera_for(hass, connection.user, msg["camera"]).day(start.date(), today)
    except IcseeError as err:
        connection.send_error(msg["id"], "camera_unavailable", str(err))
        return
    spans = [(rec.start, rec.end) for rec in found if rec.motion or not motion]
    if motion:
        connection.send_result(msg["id"], {"ranges": merged(spans, start, PEOPLE_GAP), "enabled": True})
        return
    connection.send_result(msg["id"], {
        "day": start.date().isoformat(),
        "today": today.isoformat(),
        "ranges": merged(spans, start, 2),
    })


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/recordings",
        vol.Optional("channel", default=1): vol.All(int, vol.Range(min=1)),
        # Uma câmera iCSee, no lugar de um canal do DVR.
        vol.Optional("camera"): str,
        vol.Optional("day"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def websocket_recordings(hass, connection, msg):
    """Say which stretches of one day a channel has on disk, for the timeline."""
    if "camera" in msg:
        await _send_icsee(hass, connection, msg, motion=False)
        return
    entry, client = loaded_entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "DVR not loaded")
        return
    check_channel(hass, connection.user, entry, msg["channel"])
    try:
        start = _asked_day(msg)
    except ValueError:
        connection.send_error(msg["id"], "invalid_day", "day must be YYYY-MM-DD")
        return
    try:
        ended = start.date() < dt_util.now().date()
        found = await client.day_recordings(
            msg["channel"],
            start.date(),
            RECORDINGS_TTL_PAST if ended else RECORDINGS_TTL_TODAY,
        )
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "dvr_unavailable", str(err))
        return
    connection.send_result(
        msg["id"],
        {
            "entry_id": entry.entry_id,
            "day": start.date().isoformat(),
            "today": dt_util.now().date().isoformat(),
            "channels": entry.options.get(
                CONF_CHANNELS, entry.data.get(CONF_CHANNELS, DEFAULT_CHANNELS)
            ),
            "ranges": merged(((rec.start, rec.end) for rec in found), start, 2),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/people",
        vol.Optional("channels", default=[1]): vol.All([vol.All(int, vol.Range(min=1))], vol.Length(min=1, max=64)),
        # Uma câmera iCSee: aqui os trechos são os que ela gravou por movimento.
        vol.Optional("camera"): str,
        vol.Optional("day"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def websocket_people(hass, connection, msg):
    """Say when people passed in front of the channels, as the DVR itself detected it."""
    if "camera" in msg:
        await _send_icsee(hass, connection, msg, motion=True)
        return
    entry, client = loaded_entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "DVR not loaded")
        return
    # The grid asks for every channel at once; it gets the marks of those this user may see.
    channels = [ch for ch in msg["channels"] if may_see(hass, connection.user, entry, ch)]
    if not channels:
        raise Unauthorized
    try:
        start = _asked_day(msg)
    except ValueError:
        connection.send_error(msg["id"], "invalid_day", "day must be YYYY-MM-DD")
        return
    try:
        found, enabled = await client.find_people(
            channels, start, start + timedelta(days=1, seconds=-1)
        )
    except RecordingsError as err:
        connection.send_error(msg["id"], "dvr_unavailable", str(err))
        return
    connection.send_result(
        msg["id"], {"ranges": merged(found, start, PEOPLE_GAP), "enabled": enabled}
    )
