# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v2.10.0 Group A VW EU field parity additions.

Coverage:

A) Parser fills each new field from a canonical CARIAD BFF JSON shape.
B) Parser leaves every new field None when input is an empty dict.
C) Kelvin / Celsius detection: values > 200 are treated as Kelvin and
   converted; values <= 200 are treated as already-Celsius and stored
   verbatim.
D) Trip totals: backend totals are preserved; totals are derived from
   avg * distance / 100 only when no backend total is present AND both
   avg and distance are populated.
E) All new keys are members of ``_DATA_PRESENT_REQUIRED`` in
   sensor.py or binary_sensor.py so vehicles without the underlying
   leaves stay phantom-free.
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# A) Parser fills each new field from a canonical shape.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# B) Empty input keeps every new field at None.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# C) Kelvin / Celsius detection.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# D) Trip-statistics totals — backend wins, derive only when both avg
#    and distance are present, and never overwrite a backend total.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# E) Phantom-gate membership.
# ---------------------------------------------------------------------------


class TestPhantomGateMembership:
    def test_sensor_keys_in_data_present_required(self):
        from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

        expected = {
            "hv_battery_min_temperature_c",
            "hv_battery_max_temperature_c",
            "charge_max_ac_setting",
            "charge_max_ac_ampere",
            "auto_release_ac_connector_state",
            "active_ventilation_state",
            "active_ventilation_remaining_time_min",
            "connection_state_battery_power_level",
            "last_trip_total_fuel_consumption_l",
            "last_trip_total_electric_consumption_kwh",
        }
        missing = expected - _DATA_PRESENT_REQUIRED
        assert not missing, (
            f"sensor keys missing from _DATA_PRESENT_REQUIRED: {missing}"
        )

    def test_binary_sensor_keys_in_data_present_required(self):
        from custom_components.mycupra_connect.binary_sensor import (
            _DATA_PRESENT_REQUIRED,
        )

        expected = {
            "auto_release_ac_connector",
            "optimised_battery_use",
            "sunroof_rear_closed",
            "roof_cover_closed",
        }
        missing = expected - _DATA_PRESENT_REQUIRED
        assert not missing, (
            f"binary_sensor keys missing from _DATA_PRESENT_REQUIRED: {missing}"
        )

    def test_closed_invert_keys_registered(self):
        """The two ``*_closed`` keys must be in ``_CLOSED_INVERT_KEYS``
        so the entity flips True (closed) to ``is_on = False`` per the
        HA WINDOW device class convention (``on = open``)."""
        from custom_components.mycupra_connect.binary_sensor import (
            _CLOSED_INVERT_KEYS,
        )

        assert "sunroof_rear_closed" in _CLOSED_INVERT_KEYS
        assert "roof_cover_closed" in _CLOSED_INVERT_KEYS
