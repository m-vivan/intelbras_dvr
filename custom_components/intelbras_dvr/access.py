"""Who may see each DVR channel: whoever may read its camera entity."""
from __future__ import annotations

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.websocket_api import current_connection
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


def current_user() -> User | None:
    """The user behind the websocket request being answered; None for an automation."""
    connection = current_connection.get()
    return connection.user if connection else None


def _camera_id(hass: HomeAssistant, entry: ConfigEntry, channel: int) -> str:
    # A channel without an entity gets a name no policy lists, so only broad access covers it.
    return er.async_get(hass).async_get_entity_id(
        "camera", DOMAIN, f"{entry.entry_id}_ch{channel}"
    ) or f"camera.{DOMAIN}_{entry.entry_id}_{channel}".lower()


def may_see(hass: HomeAssistant, user: User | None, entry: ConfigEntry, channel: int) -> bool:
    return user is None or user.permissions.check_entity(
        _camera_id(hass, entry, channel), POLICY_READ
    )


def check_channel(hass: HomeAssistant, user: User | None, entry: ConfigEntry, channel: int) -> None:
    if not may_see(hass, user, entry, channel):
        raise Unauthorized(entity_id=_camera_id(hass, entry, channel), permission=POLICY_READ)
