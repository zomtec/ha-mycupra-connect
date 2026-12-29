# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""System Health for MyCupra Connect.

Surfaces integration-wide diagnostics in HA's Settings → System → Repairs
panel under "System Health". Visible at-a-glance:
- Integration version
- Configured brands + entry count
- Last successful poll per entry

v2.0.0 (Big-Bang) — parity with upstream v2.0.1-beta.8.
Drop-in handler registered automatically by HA when this module exists.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components import system_health
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN


@callback
def async_register(
    hass: HomeAssistant, register: system_health.SystemHealthRegistration
) -> None:
    """Register the system_health callback (HA-invoked at startup)."""
    register.async_register_info(_system_health_info)


async def _system_health_info(hass: HomeAssistant) -> dict[str, Any]:
    """Return key system-health metrics for the Repairs UI panel."""
    info: dict[str, Any] = {}

    entries = hass.config_entries.async_entries(DOMAIN)
    info["configured_entries"] = len(entries)

    if not entries:
        return info

    # Integration version from manifest. (HA audit — dropped a dead first branch
    # that called `hass.helpers.aiohttp_client.async_get_loaded_integration`, which
    # isn't a real API and always raised into this fallback; also `hass.helpers` is
    # deprecated. `async_get_integration` is the correct, only path.)
    try:
        from homeassistant.loader import async_get_integration  # noqa: PLC0415
        integration = await async_get_integration(hass, DOMAIN)
        info["version"] = integration.version
    except Exception:  # noqa: BLE001
        info["version"] = "unknown"

    # Per-entry brand + last poll
    brands: list[str] = []
    last_polls: list[str] = []

    for entry in entries:
        coord = entry.runtime_data if hasattr(entry, "runtime_data") else None
        if coord is None:
            continue

        brand = entry.data.get("brand", "?")
        brands.append(brand)

        last_poll = getattr(coord, "_last_successful_poll_at", None)
        if last_poll is not None:
            last_polls.append(f"{brand}: {last_poll.isoformat(timespec='seconds')}")

    if brands:
        info["brands"] = ", ".join(sorted(set(brands)))
    if last_polls:
        info["last_polls"] = " | ".join(last_polls)

    return info
