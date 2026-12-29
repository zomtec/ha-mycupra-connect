# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Porsche departure timers, climate state, AC charging limit, charging reason,
hibernation mode and plain status reads.

Shapes from My Porsche 21.26.46:

- ``DEPARTURES.value`` is ``{lastModified?, list?}`` with entries
  ``{id, isEnabled, triggerDateTimeWithOffset, repeatOn?, chargingOption,
  preferredChargingTimes?, circle?, isClimatizationEnabled}``;
  ``triggerDateTimeWithOffset`` is an ISO 8601 string with an offset.
- ``DEPARTURES_EDIT`` takes ``{spin?, list?}`` with the same entries.
  ``TIMERS_DISABLE`` takes a list of a different model (``TIMERS``), so it is
  not the way to switch a departure off.
- ``HVAC_SUMMARY.value`` is ``{type, status, targetTemperature? (Kelvin), ...}``
  with ``status`` one of OFF, ON, HEATING, COOLING, VENTILATING, HOLDING,
  HEATING_HOLD, COOLING_HOLD, VENTILATING_HOLD, ERROR.
- ``CHARGING_SETTINGS.value.acChargingCurrentLimitA`` is the AC limit;
  ``CHARGING_SETTINGS_AC_CURRENT_LIMIT_EDIT`` takes
  ``{spin?, acChargingCurrentLimitA}``.
- ``CHARGING_SUMMARY.value.reason`` is ``{error?, warning?, pause?}``.
- ``HIBERNATION_MODE.value`` is ``{lastModified?, isEnabled}``.
- The app's plain status read sends no ``wakeUpJob``; only its refresh does.
"""
from __future__ import annotations




_VIN = "WP0ZZZ99ZTS300001"


def _number_keys(brand: str, vehicle: dict) -> set[str]:
    """Run the number platform's per-VIN builder and return the keys it makes."""
    from unittest.mock import MagicMock, patch

    from custom_components.mycupra_connect import number as number_mod

    coord = MagicMock()
    coord.is_read_only.return_value = False
    coord.is_companion.return_value = False
    coord.read_capability_hidden.return_value = False
    coord.command_capability_supported.return_value = None
    coord.command_method_available.return_value = True
    entry = MagicMock()
    entry.runtime_data = coord
    entry.data = {"brand": brand}
    captured: dict = {}

    def _capture(_entry, _coord, _add, build):
        captured["build"] = build

    with patch.object(number_mod, "register_dynamic_spawner", _capture), \
            patch.object(number_mod, "drop_retired_climate", lambda *a: None), \
            patch.object(number_mod, "drop_unsendable_controls", lambda *a: None), \
            patch.object(number_mod, "_companion_can_sync", lambda *a: False):
        import asyncio
        asyncio.run(number_mod.async_setup_entry(MagicMock(), entry, lambda *a: None))
        built = captured["build"](_VIN, vehicle)
    return {e.entity_description.key for e in built if hasattr(e, "entity_description")}


class TestAcLimitSlider:
    def test_porsche_without_the_value_gets_no_slider(self) -> None:
        keys = _number_keys("porsche", {"has_battery": True})
        assert "max_charge_current" not in keys

    def test_porsche_with_the_value_gets_the_slider(self) -> None:
        keys = _number_keys("porsche", {"has_battery": True, "max_charge_current": 16})
        assert "max_charge_current" in keys

    def test_other_brands_are_unchanged(self) -> None:
        keys = _number_keys("volkswagen", {"has_battery": True})
        assert "max_charge_current" in keys
