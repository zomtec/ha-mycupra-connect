# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.11.0 — Issue #91 closure (light status + service days +
max charge current).

Three groups:

- ``TestNewVehicleDataFields`` — defaults are sane, to_dict round-trips.
- ``TestVWEUParseLights`` — defensive light-array parsing handles the
  three documented element shapes (``{name,status}``, ``{id,status}``,
  ``{location.position,status}``) plus aggregate fallback when the
  shape is unrecognised.
- ``TestServiceDaysFields`` — both VW EU and Skoda parsers populate
  the new int day-count fields alongside the existing date sensors.
- ``TestSensorRegistration`` — all five new entity descriptions are in
  the platform tables with the right icons / units / conditions, and
  the data-present gate covers the new keys.
"""

from __future__ import annotations



# ─────────────────────────────────────────────────────────────────────────────
# VehicleData
# ─────────────────────────────────────────────────────────────────────────────


class TestNewVehicleDataFields:
    def test_defaults_are_safe(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="V1")
        assert d.service_due_in_days is None
        assert d.oil_service_due_in_days is None
        assert d.lights_on is None
        assert d.lights_count is None
        assert d.lights_individual == {}

    def test_to_dict_round_trip(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(
            vin="V1",
            service_due_in_days=42,
            oil_service_due_in_days=120,
            lights_on=True,
            lights_count=2,
            lights_individual={"frontLeft": True, "frontRight": False},
        )
        out = d.to_dict()
        assert out["service_due_in_days"] == 42
        assert out["oil_service_due_in_days"] == 120
        assert out["lights_on"] is True
        assert out["lights_count"] == 2
        assert out["lights_individual"] == {
            "frontLeft": True, "frontRight": False,
        }


# ─────────────────────────────────────────────────────────────────────────────
# VW EU light-array parsing — defensive shape handling
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Service days fields — populated alongside the existing DATE sensors
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Sensor / binary_sensor registration
# ─────────────────────────────────────────────────────────────────────────────


class TestSensorRegistration:
    def test_three_new_sensors_registered(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        keys = {desc.key for desc in SENSOR_DESCRIPTIONS}
        for k in (
            "service_due_in_days",
            "oil_service_due_in_days",
            "lights_count",
            "max_charge_current_a",
        ):
            assert k in keys, f"missing sensor: {k}"

    def test_lights_on_binary_sensor_registered(self):
        from custom_components.mycupra_connect.binary_sensor import (
            BINARY_DESCRIPTIONS,
        )

        keys = {desc.key for desc in BINARY_DESCRIPTIONS}
        assert "lights_on" in keys

    def test_max_charge_current_a_uses_ampere_unit(self):
        """Sensor must show as "16 A" not "16" — verified with HA's
        SensorDeviceClass.CURRENT."""
        from homeassistant.const import UnitOfElectricCurrent
        from homeassistant.components.sensor import SensorDeviceClass
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "max_charge_current_a")
        assert desc.native_unit_of_measurement == UnitOfElectricCurrent.AMPERE
        assert desc.device_class == SensorDeviceClass.CURRENT
        assert desc.condition == "electric"
        # Reads from the existing max_charge_current field — no schema
        # duplication, just a different unit-aware presentation.
        assert desc.data_key == "max_charge_current"

    def test_service_days_sensor_uses_days_unit(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "service_due_in_days")
        assert desc.native_unit_of_measurement == "d"
        assert desc.entity_category.value == "diagnostic"

    def test_lights_count_in_data_present_required(self):
        """Phantom-entity prevention: only registers when data exists."""
        from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

        assert "lights_count" in _DATA_PRESENT_REQUIRED

    def test_lights_on_in_binary_sensor_data_present_required(self):
        from custom_components.mycupra_connect.binary_sensor import (
            _DATA_PRESENT_REQUIRED,
        )

        assert "lights_on" in _DATA_PRESENT_REQUIRED

    def test_oil_service_days_combustion_only(self):
        """Only ICE / hybrid vehicles get the oil-service entity."""
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "oil_service_due_in_days"
        )
        assert desc.condition == "combustion"
