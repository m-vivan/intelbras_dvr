"""Who may change the DVR's login and who may watch each channel."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.intelbras_dvr import async_setup, frontend, media_source, playback
from custom_components.intelbras_dvr.const import DOMAIN
from custom_components.intelbras_dvr.dvr import IntelbrasClient, ProbeResult, Recording

DATA = {"host": "10.0.50.2", "username": "dvr-user", "password": "dvr-pass", "channels": 2}
NEW = {"host": "10.0.50.9", "username": "new-user", "password": "new-pass"}
DAY = "2026-01-10"
NOTHING: dict = {}
ONLY_FIRST = {"entities": {"entity_ids": {"camera.first": {"read": True}}}}
EVERYTHING = {"entities": True}
HOUR = [Recording(1, datetime(2026, 1, 10, 1), datetime(2026, 1, 10, 2))]


def _entry(hass: HomeAssistant, **data) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={**DATA, **data}, title="DVR")
    entry.add_to_hass(hass)
    return entry


async def _apply(hass: HomeAssistant, context: Context | None = None) -> list[str]:
    """Call the action; answers the addresses it tried."""
    tried: list[str] = []

    async def probe(self, *_args, **_kwargs) -> ProbeResult:
        tried.append(self.base)
        return ProbeResult(True, 200, 5000)

    with (
        patch.object(IntelbrasClient, "probe", probe),
        patch("custom_components.intelbras_dvr.apply_helper.discover_mac", return_value=None),
        patch("custom_components.intelbras_dvr.apply_helper._write_last_result"),
        patch.object(hass.config_entries, "async_reload", AsyncMock()),
    ):
        await hass.services.async_call(
            DOMAIN, "apply_credentials", NEW, blocking=True, context=context
        )
    return tried


async def test_a_common_user_cannot_change_the_login(hass: HomeAssistant) -> None:
    await async_setup(hass, {})
    entry = _entry(hass)
    user = MockUser(is_owner=False).add_to_hass(hass)
    user.mock_policy(EVERYTHING)
    with pytest.raises(Unauthorized):
        await _apply(hass, Context(user_id=user.id))
    assert dict(entry.data) == DATA


@pytest.mark.parametrize("who", ["admin", "automation"])
async def test_admins_and_automations_still_can(hass: HomeAssistant, who) -> None:
    await async_setup(hass, {})
    entry = _entry(hass)
    context = None
    if who == "admin":
        context = Context(user_id=MockUser(is_owner=True).add_to_hass(hass).id)
    await _apply(hass, context)
    assert entry.data["host"] == NEW["host"]
    assert entry.data["password"] == NEW["password"]


async def test_the_new_login_is_tried_on_the_configured_port(hass: HomeAssistant) -> None:
    await async_setup(hass, {})
    _entry(hass, http_port=8080)
    assert await _apply(hass) == ["http://10.0.50.9:8080"]


@pytest.fixture
async def ask(hass: HomeAssistant, hass_ws_client, hass_admin_user):
    """Send websocket requests as a user with the policy given."""
    entry = _entry(hass)
    for channel, name in ((1, "first"), (2, "second")):
        er.async_get(hass).async_get_or_create(
            "camera", DOMAIN, f"{entry.entry_id}_ch{channel}",
            config_entry=entry, suggested_object_id=name,
        )
    client = IntelbrasClient("10.0.50.2", "dvr-user", "dvr-pass")
    client.day_recordings = AsyncMock(return_value=HOUR)
    client.find_people = AsyncMock(return_value=([], True))
    hass.data[DOMAIN] = {entry.entry_id: {"client": client}}

    assert await async_setup_component(hass, "websocket_api", {})
    for command in (
        frontend.websocket_recordings, frontend.websocket_people,
        playback.websocket_start, playback.websocket_live,
    ):
        websocket_api.async_register_command(hass, command)

    source = media_source.IntelbrasMediaSource(hass)

    @websocket_api.websocket_command({"type": "test/media", "action": str, "identifier": str})
    @websocket_api.async_response
    async def media(_hass, connection, msg) -> None:
        # What Home Assistant's own commands do: the source is never told who asks.
        item = SimpleNamespace(identifier=msg["identifier"])
        if msg["action"] == "resolve":
            connection.send_result(msg["id"], (await source.async_resolve_media(item)).url)
            return
        found = await source.async_browse_media(item)
        connection.send_result(msg["id"], [child.title for child in found.children])

    websocket_api.async_register_command(hass, media)
    session = SimpleNamespace(url="/video", token="token", viewers=set())
    with (
        patch.object(playback, "async_open_session", AsyncMock(return_value=session)),
        patch.object(media_source, "async_open_session", AsyncMock(return_value=session)),
        patch.object(playback, "async_open_live", AsyncMock(return_value=session)),
    ):
        socket = None

        async def send(policy: dict, message: dict) -> dict:
            nonlocal socket
            if socket is None:
                hass_admin_user.groups = []
                hass_admin_user.mock_policy(policy)
                socket = await hass_ws_client(hass)
            await socket.send_json_auto_id(message)
            answer = await socket.receive_json()
            while answer["type"] != "result":
                answer = await socket.receive_json()
            return answer

        send.client = client
        send.entry_id = entry.entry_id
        yield send


def _requests(entry_id: str, channel: int) -> list[dict]:
    media = {"type": "test/media", "action": "browse"}
    return [
        {"type": f"{DOMAIN}/recordings", "channel": channel, "day": DAY},
        {"type": f"{DOMAIN}/people", "channels": [channel], "day": DAY},
        {"type": f"{DOMAIN}/playback/start", "channel": channel, "day": DAY, "second": 3600},
        {"type": f"{DOMAIN}/live/start", "channel": channel},
        {**media, "identifier": f"DAY|{entry_id}|{channel}"},
        {**media, "identifier": f"FILES|{entry_id}|{channel}|20260110"},
        {**media, "identifier": f"HOUR|{entry_id}|{channel}|20260110|01"},
        {**media, "action": "resolve",
         "identifier": f"PLAY|{entry_id}|{channel}|20260110010000|20260110010500"},
    ]


@pytest.mark.parametrize("number", range(8))
@pytest.mark.parametrize(
    ("policy", "channel", "allowed"),
    [
        pytest.param(NOTHING, 1, False, id="no-cameras"),
        pytest.param(ONLY_FIRST, 1, True, id="own-camera"),
        pytest.param(ONLY_FIRST, 2, False, id="other-camera"),
        pytest.param(ONLY_FIRST, 9, False, id="channel-without-a-camera"),
        pytest.param(EVERYTHING, 2, True, id="all-cameras"),
        pytest.param(EVERYTHING, 9, True, id="all-cameras-without-one"),
    ],
)
async def test_a_channel_follows_its_camera(ask, number, policy, channel, allowed) -> None:
    answer = await ask(policy, _requests(ask.entry_id, channel)[number])
    assert answer["success"] is allowed
    if not allowed:
        assert answer["error"]["code"] == "unauthorized"
        ask.client.day_recordings.assert_not_called()
        ask.client.find_people.assert_not_called()


async def test_the_grid_gets_the_people_of_the_allowed_channels(ask) -> None:
    answer = await ask(ONLY_FIRST, {"type": f"{DOMAIN}/people", "channels": [1, 2], "day": DAY})
    assert answer["success"]
    assert ask.client.find_people.call_args.args[0] == [1]


@pytest.mark.parametrize(("policy", "count"), [(NOTHING, 0), (ONLY_FIRST, 1), (EVERYTHING, 2)])
async def test_the_media_panel_lists_the_allowed_channels(ask, policy, count) -> None:
    answer = await ask(policy, {"type": "test/media", "action": "browse", "identifier": ""})
    assert len(answer["result"]) == count
