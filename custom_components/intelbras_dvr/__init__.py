"""Setup do intelbras_dvr + serviço apply_credentials."""
from __future__ import annotations

import logging
from functools import partial

import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .apply_helper import apply_credentials
from .const import (
    CONF_CAMERA,
    CONF_EVENT_CODES,
    CONF_HTTP_PORT,
    CONF_KIND,
    DATA_COORDINATOR,
    DATA_LISTENER,
    DEFAULT_EVENT_CODES,
    DEFAULT_HTTP_PORT,
    DOMAIN,
    KIND_TAPO,
    PLATFORMS,
    TAPO_CAMERAS,
)
from .coordinator import IntelbrasCoordinator
from .dvr import IntelbrasClient
from .event_listener import IntelbrasEventListener
from .frontend import async_setup_frontend
from .tapo import TapoCamera, official_query

_LOGGER = logging.getLogger(__name__)

SERVICE_APPLY = "apply_credentials"

CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.Schema({})}, extra=vol.ALLOW_EXTRA)

APPLY_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Required(CONF_HOST): cv.string,
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_PASSWORD): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Registra o serviço uma única vez."""
    hass.data.setdefault(DOMAIN, {})

    async def _apply(call: ServiceCall) -> None:
        entries = [
            item for item in hass.config_entries.async_entries(DOMAIN) if item.data.get(CONF_KIND) != KIND_TAPO
        ]
        target_id = call.data.get("entry_id")
        entry: ConfigEntry | None = None
        if target_id:
            entry = next((e for e in entries if e.entry_id == target_id), None)
            if entry is None:
                raise HomeAssistantError(f"entry_id {target_id} não encontrada.")
        elif len(entries) == 1:
            entry = entries[0]
        elif len(entries) > 1:
            raise HomeAssistantError(
                "Múltiplas instalações: especifique entry_id na chamada."
            )

        host = call.data[CONF_HOST]
        user = call.data[CONF_USERNAME]
        pwd = call.data[CONF_PASSWORD]

        outcome = await apply_credentials(hass, host, user, pwd, entry)
        if not outcome.ok:
            persistent_notification.async_create(
                hass,
                outcome.message,
                title="DVR Selfhost",
                notification_id="intelbras_dvr_apply",
            )
            raise HomeAssistantError(f"Login falhou: {outcome.message}")

        persistent_notification.async_create(
            hass,
            outcome.message
            + (" — câmeras recarregadas" if outcome.generic_updated else ""),
            title="DVR Selfhost",
            notification_id="intelbras_dvr_apply",
        )

        if entry is not None:
            await hass.config_entries.async_reload(entry.entry_id)


    async_register_admin_service(hass, DOMAIN, SERVICE_APPLY, _apply, schema=APPLY_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Inicializa uma instalação do DVR, ou o cartão de uma câmera Tapo."""
    if entry.data.get(CONF_KIND) == KIND_TAPO:
        # Nada é pedido à câmera aqui: ela só é procurada quando alguém abre a linha do tempo.
        await async_setup_frontend(hass)
        hass.data.setdefault(TAPO_CAMERAS, {})[entry.data[CONF_CAMERA]] = TapoCamera(
            entry.data[CONF_HOST],
            entry.data[CONF_PASSWORD],
            official=partial(official_query, hass, entry.data[CONF_HOST]),
        )
        entry.async_on_unload(entry.add_update_listener(_update_listener))
        return True
    client = IntelbrasClient(
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        http_port=entry.options.get(
            CONF_HTTP_PORT, entry.data.get(CONF_HTTP_PORT, DEFAULT_HTTP_PORT)
        ),
    )
    coordinator = IntelbrasCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    await async_setup_frontend(hass)

    hass.data[DOMAIN].setdefault(entry.entry_id, {})
    hass.data[DOMAIN][entry.entry_id][DATA_COORDINATOR] = coordinator
    hass.data[DOMAIN][entry.entry_id]["client"] = client

    codes = entry.options.get(
        CONF_EVENT_CODES, entry.data.get(CONF_EVENT_CODES, DEFAULT_EVENT_CODES)
    )
    listener = IntelbrasEventListener(hass, entry, client, codes)
    hass.data[DOMAIN][entry.entry_id][DATA_LISTENER] = listener

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    listener.start()
    entry.async_on_unload(entry.add_update_listener(_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.data.get(CONF_KIND) == KIND_TAPO:
        hass.data.get(TAPO_CAMERAS, {}).pop(entry.data[CONF_CAMERA], None)
        return True
    listener: IntelbrasEventListener | None = hass.data[DOMAIN].get(
        entry.entry_id, {}
    ).get(DATA_LISTENER)
    if listener is not None:
        await listener.stop()

    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return ok


async def _update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
