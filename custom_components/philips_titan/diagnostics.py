"""Diagnostics download (Settings -> Devices -> TV -> Download diagnostics)."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .coordinator import TitanConfigEntry
from .titan.layout import MenuLayout

TO_REDACT = {
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_MAC,
    CONF_HOST,
    "serial",
    "mac",
    "ip",
    "mqtt_username",
    "mqtt_password",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TitanConfigEntry
) -> dict[str, Any]:
    """Return diagnostics with credentials and identifiers redacted."""
    coordinator = entry.runtime_data
    tv = coordinator.tv
    data = coordinator.data
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "system_info": async_redact_data(coordinator.system_info, TO_REDACT),
        "state": async_redact_data(asdict(data), TO_REDACT) if data else None,
        "last_update_success": coordinator.last_update_success,
        "last_exception": repr(coordinator.last_exception)
        if coordinator.last_exception
        else None,
        "update_interval_s": coordinator.update_interval.total_seconds()
        if coordinator.update_interval
        else None,
        "lounge_hs": coordinator.lounge_hs,
        "mqtt": {
            "enabled": bool(entry.options.get("mqtt_username")),
            "connected": coordinator.mqtt_connected,
        },
        "quirks": {
            "name": tv.quirks.name,
            "unsafe_requests": [f"{m} {p}" for m, p in tv.quirks.unsafe_requests],
            "mute_flag_ignored": tv.quirks.mute_flag_ignored,
        },
        # what is needed to support another model (see docs/api.md, quirks.py)
        "menu": {
            "layout_detected": tv.layout.detected,
            "layout": _layout_summary(tv.layout),
            "structure": tv.menu_structure_raw,
        },
        "client": {
            "min_interval": tv.min_interval,
            "write_interval": tv.write_interval,
            "key_interval": tv.key_interval,
            "cooldown_remaining_s": round(tv.cooldown_remaining, 1),
        },
    }


def _layout_summary(layout: MenuLayout) -> dict[str, Any]:
    """Return the detected Ambilight menu nodes and styles (no identifiers)."""
    return {
        "style_node": [layout.style.id, layout.style.sid],
        "off_node": layout.off,
        "categories": [[n.id, n.sid] for n in layout.categories],
        "brightness": asdict(layout.brightness) if layout.brightness else None,
        "saturation": asdict(layout.saturation) if layout.saturation else None,
        "styles": [[s.key, s.name, s.category, s.item] for s in layout.styles],
    }
