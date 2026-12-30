"""Aplica credenciais/IP do DVR e atualiza câmeras generic existentes."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import (
    CONF_HTTP_PORT,
    CONF_RTSP_PORT,
    DATA_COORDINATOR,
    DATA_MAC,
    DEFAULT_HTTP_PORT,
    DEFAULT_RTSP_PORT,
    DOMAIN,
)
from .dvr import IntelbrasClient, discover_mac

_LOGGER = logging.getLogger(__name__)

_HA_FIX_OVERRIDES = "/config/ha_fix_overrides.json"
_LAST_RESULT_FILE = "/config/dvr_last_result.txt"
_URL_KEYS = ("still_image_url", "stream_source")
_SCHEME_PORTS = {"http": 80, "https": 443, "rtsp": 554}
_URL_RE = re.compile(
    r"(?P<scheme>\w+)://(?:[^/?#]*@)?(?P<host>[^/?#:@]+)(?::(?P<port>\d+))?(?=[/?#]|$)"
)
_EMBEDDED_AUTH_RE = re.compile(r"://[^/?#]*@")


@dataclass
class ApplyOutcome:
    """Resultado consolidado da aplicação de credenciais."""

    ok: bool
    message: str
    mac: str | None = None
    generic_updated: int = 0
    integration_updated: bool = False
    needs_restart: bool = False


def _timestamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _format_result(message: str) -> str:
    return f"[{_timestamp()}] {message}"


def _write_last_result(message: str) -> None:
    try:
        Path(_LAST_RESULT_FILE).write_text(_format_result(message), encoding="utf-8")
    except OSError as err:
        _LOGGER.debug("Não foi possível gravar %s: %s", _LAST_RESULT_FILE, err)


def _write_mac_override(mac: str) -> None:
    path = Path(_HA_FIX_OVERRIDES)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["dvr_mac"] = mac.lower()
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as err:
        _LOGGER.warning("Não foi possível gravar override MAC em %s: %s", path, err)


def _dvr_ports(entry: ConfigEntry | None) -> set[int]:
    config = {**entry.data, **entry.options} if entry else {}
    return {
        config.get(CONF_RTSP_PORT, DEFAULT_RTSP_PORT),
        config.get(CONF_HTTP_PORT, DEFAULT_HTTP_PORT),
    }


def _repoint_url(url: str, hosts: set[str], ports: set[int], host: str) -> str | None:
    """The URL on the DVR's current address, or None when it is another device's."""
    match = _URL_RE.match(url)
    if match is None or match["host"].lower() not in hosts:
        return None
    if int(match["port"] or _SCHEME_PORTS.get(match["scheme"].lower(), 0)) not in ports:
        return None
    return url[: match.start("host")] + host + url[match.end("host") :]


def _patch_generic_cameras(
    hass: HomeAssistant,
    hosts: set[str],
    ports: set[int],
    host: str,
    username: str,
    password: str,
) -> list[str]:
    updated: list[str] = []
    for entry in hass.config_entries.async_entries("generic"):
        options = dict(entry.options)
        urls = {key: str(options[key]) for key in _URL_KEYS if options.get(key)}
        repointed = {
            key: new
            for key, url in urls.items()
            if (new := _repoint_url(url, hosts, ports, host))
        }
        if not repointed:
            continue
        # A camera has one login for both URLs: the DVR's must not reach another device.
        if len(repointed) == len(urls):
            repointed = {k: _EMBEDDED_AUTH_RE.sub("://", v, 1) for k, v in repointed.items()}
            repointed |= {CONF_USERNAME: username, CONF_PASSWORD: password}
        new_options = {**options, **repointed}
        if new_options == options:
            continue
        hass.config_entries.async_update_entry(entry, options=new_options)
        _LOGGER.info("Generic camera %s updated to the DVR at %s", entry.title, host)
        updated.append(entry.entry_id)
    return updated


async def async_sync_generic_cameras(
    hass: HomeAssistant,
    entry: ConfigEntry | None,
    host: str,
    username: str,
    password: str,
    previous_host: str | None = None,
) -> int:
    """Point the DVR's generic cameras at its current host and reload the changed ones."""
    hosts = {known.lower() for known in (host, previous_host) if known}
    updated = _patch_generic_cameras(
        hass, hosts, _dvr_ports(entry), host, username, password
    )
    for entry_id in updated:
        hass.async_create_task(hass.config_entries.async_reload(entry_id))
    return len(updated)


async def apply_credentials(
    hass: HomeAssistant,
    host: str,
    username: str,
    password: str,
    entry: ConfigEntry | None = None,
) -> ApplyOutcome:
    """Valida credenciais, aprende MAC e aplica nas câmeras/integração."""
    config = {**entry.data, **entry.options} if entry else {}
    client = IntelbrasClient(
        host, username, password, http_port=config.get(CONF_HTTP_PORT, DEFAULT_HTTP_PORT)
    )
    probe = await client.probe()
    if not probe.ok:
        message = f"FAIL: {probe.error} (HTTP={probe.http_code})"
        _write_last_result(message)
        return ApplyOutcome(False, message)

    mac = await hass.async_add_executor_job(discover_mac, host)
    if mac:
        await hass.async_add_executor_job(_write_mac_override, mac)

    generic_updated = await async_sync_generic_cameras(
        hass,
        entry,
        host,
        username,
        password,
        previous_host=entry.data[CONF_HOST] if entry else None,
    )
    integration_updated = False

    if entry is not None:
        new_data = {
            **entry.data,
            CONF_HOST: host,
            CONF_USERNAME: username,
            CONF_PASSWORD: password,
        }
        if mac:
            new_data[DATA_MAC] = mac
        hass.config_entries.async_update_entry(entry, data=new_data)
        integration_updated = True
        coord = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get(DATA_COORDINATOR)
        if coord is not None:
            coord.client.host = host
            coord.client.username = username
            coord.client.password = password
            if mac:
                coord._mac = mac  # noqa: SLF001
            coord.set_last_result(
                f"OK: {host} validado"
                + (f" (MAC {mac})" if mac else " (MAC desconhecido)")
            )

    if generic_updated:
        message = (
            f"OK: {host} login ok"
            + (f", MAC {mac}" if mac else ", MAC não descoberto")
            + f", {generic_updated} câmeras atualizadas"
        )
    elif integration_updated:
        message = (
            f"OK: {host} validado"
            + (f" (MAC {mac})" if mac else " (MAC desconhecido)")
        )
    else:
        message = (
            f"OK: {host} login ok"
            + (f", MAC {mac}" if mac else "")
            + ", nenhuma câmera precisou de alteração"
        )

    _write_last_result(message)
    return ApplyOutcome(
        ok=True,
        message=message,
        mac=mac,
        generic_updated=generic_updated,
        integration_updated=integration_updated,
        needs_restart=False,
    )
