# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Škoda battery State-of-Health (MyŠkoda 8.16.0, vc 260821007).

``GET api/v1/vehicle-information/{vin}/battery-health`` → BatteryHealthStatusDto
{status: HEALTHY|NEEDS_MAINTENANCE|UNAVAILABLE, remainingCapacity: int|null,
carCapturedTimestamp}. remainingCapacity fills the existing ``battery_soh_pct``
(rounded int, like the VW/Audi BFF read); status rides along as
``battery_health_status`` for the sensor attribute. The read is capability-gated
on BATTERY_HEALTH_STATE but permissive when the list is unknown, and a 403/404
parks the VIN for the client's lifetime.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from custom_components.mycupra_connect.cariad._capabilities import cap_id_for

VIN = "TMBJJ7NX1M0000009"


# ── parse ────────────────────────────────────────────────────────────────────


# ── soft-fail ────────────────────────────────────────────────────────────────


# ── capability gate ──────────────────────────────────────────────────────────


def test_capability_id_is_mapped_for_the_gate() -> None:
    assert cap_id_for("skoda", "command_battery_health") == "BATTERY_HEALTH_STATE"
    assert cap_id_for("skoda", "command_public_api_keys") == "PUBLIC_API_KEY_MANAGEMENT"


# ── sensor attribute ─────────────────────────────────────────────────────────


def _soh_sensor(vehicle: dict[str, Any]) -> Any:
    from custom_components.mycupra_connect.sensor import VagConnectSensor

    sensor = VagConnectSensor.__new__(VagConnectSensor)
    sensor.entity_description = MagicMock()
    sensor.entity_description.key = "battery_soh_pct"
    sensor._vin = VIN
    sensor.coordinator = SimpleNamespace(data={VIN: vehicle})
    return sensor


def test_status_rides_as_attribute_of_the_soh_sensor() -> None:
    sensor = _soh_sensor({"battery_soh_pct": 92, "battery_health_status": "HEALTHY"})
    assert sensor._key_platform_attributes() == {"health_status": "HEALTHY"}


def test_no_attribute_when_status_absent() -> None:
    sensor = _soh_sensor({"battery_soh_pct": 92})
    assert sensor._key_platform_attributes() is None
