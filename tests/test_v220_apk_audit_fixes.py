"""v2.20.0 — APK-audit command route/payload corrections (byte-identical to the
current official apps). Every route + JSON field pinned here was verified against
the fresh Google-Play APK (Audi 5.6.0 / VW-EU 4.1.1 / myVW 2026.5.27 / Skoda
8.14.0 / SEAT+CUPRA 2.19.1). These are read-vs-write field traps and copied-enum
values that were silently rejected before.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from custom_components.mycupra_connect.cariad.api.seat_cupra import SeatCupraClient


def _url_body(client: object) -> tuple[str, dict]:
    a = client._post.call_args
    return a.args[0], a.kwargs.get("json")


# ── Skoda ───────────────────────────────────────────────────────────────


# ── SEAT / CUPRA (OLA) ──────────────────────────────────────────────────


def _sc() -> SeatCupraClient:
    c = SeatCupraClient(MagicMock(), "cupra", "u@t.de", "pw")
    c._post = AsyncMock()  # type: ignore[method-assign]
    return c


def test_seatcupra_battery_care_enabled_field() -> None:
    c = _sc()
    asyncio.run(c.command_set_battery_care("VIN1", True))
    url, body = _url_body(c)
    assert url.endswith("/charging/battery-care")
    assert body == {"enabled": True}  # not batteryCareMode


def test_seatcupra_battery_care_target_field() -> None:
    c = _sc()
    asyncio.run(c.command_set_battery_care_target("VIN1", 80))
    _, body = _url_body(c)
    assert body == {"targetSocPercentage": 80}  # not targetSOC_pct


def test_seatcupra_target_soc_update_settings_route() -> None:
    c = _sc()
    asyncio.run(c.command_set_target_soc("VIN1", 70))
    url, body = _url_body(c)
    assert url.endswith("/charging/actions/update-settings")  # not bare /charging/actions
    assert body == {"targetSocPercentage": 70}


def test_seatcupra_climate_temp_settings_route_celsius() -> None:
    c = _sc()
    asyncio.run(c.command_set_climate_temperature("VIN1", 21.5))
    url, body = _url_body(c)
    assert url.endswith("/v2/vehicles/VIN1/climatisation/settings")
    assert body == {"targetTemperatureInCelsius": 21.5}  # not Kelvin targetTemperature_K


# ── VW-NA (con-veh.net) ─────────────────────────────────────────────────
