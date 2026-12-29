# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2068 — the climate entity must not pass the OUTSIDE temperature off as the
cabin ``current_temperature``.

A Škoda Elroq owner saw ``current_temperature`` track the outside-temperature
sensor to the second, even while climate control was running. The old code
literally returned ``outside_temp``. The fix: ``current_temperature`` reads a
dedicated cabin field (``cabin_temp_c``), and when the feed carries no cabin
temperature the attribute is omitted (None) rather than showing the outside
value — an empty reading is honest, a wrong one implies the cabin is already as
cold as the street.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.mycupra_connect.climate import VagClimate

VIN = "WVWZZZTESTVIN2068"


def _coord(vehicle: dict) -> MagicMock:
    coord = MagicMock()
    coord.command_method_available = MagicMock(return_value=True)
    coord.data = {VIN: dict(vehicle)}
    return coord


def test_current_temperature_never_falls_back_to_outside_temp() -> None:
    e = VagClimate(_coord({"outside_temp": 7.0}), VIN)
    # The outside temperature must NOT leak into the cabin reading.
    assert e.current_temperature is None


def test_climate_unit_is_celsius_like_the_cabin_fields() -> None:
    from homeassistant.const import UnitOfTemperature

    e = VagClimate(_coord({}), VIN)
    assert e.temperature_unit == UnitOfTemperature.CELSIUS
