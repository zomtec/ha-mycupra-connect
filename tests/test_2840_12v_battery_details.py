# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2840 — four more readings of the 12 V battery from DID 0x2AF7.

The "Low_voltage_battery" envelope also holds the internal resistance, the
reference value the car keeps beside it, a second aging figure (power) and the
taught-in capacity. On an ID.7 three of them sit one ``Structure`` level deeper
than the values read before.
"""
from __future__ import annotations



from custom_components.mycupra_connect.cariad.models import VehicleData
from custom_components.mycupra_connect.sensor import (
    _DATA_PRESENT_REQUIRED,
    SENSOR_DESCRIPTIONS,
)

NEW_12V = (
    "battery_12v_resistance_mohm",
    "battery_12v_resistance_reference_mohm",
    "battery_12v_power_health_pct",
    "battery_12v_taught_capacity_ah",
)


def test_the_sensors_exist_once_and_are_gated() -> None:
    found = {s.key: s for s in SENSOR_DESCRIPTIONS if s.key in NEW_12V}
    assert set(found) == set(NEW_12V)
    assert [s.key for s in SENSOR_DESCRIPTIONS if s.key in NEW_12V] == list(NEW_12V)
    for key, desc in found.items():
        assert desc.data_key == desc.translation_key == key
        assert hasattr(VehicleData(vin="X"), key)
        assert key in _DATA_PRESENT_REQUIRED  # no phantom entity on other cars
