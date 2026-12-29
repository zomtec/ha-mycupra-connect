# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.10.0 — PHEV range triple (#94) + Audi dieselRange (#91).

Three groups:

- ``TestVehicleDataFields`` — VehicleData has the new fields with safe
  defaults so old code reading ``.electric_range_km`` etc. doesn't crash.
- ``TestVWEUParseRanges`` — parser populates the right field based on
  ``primaryEngine.type`` / ``secondaryEngine.type`` and back-fills
  combustion range from older ``measurements.rangeStatus.value.dieselRange``
  when no ``fuelStatus`` block exists.
- ``TestSkodaParseRanges`` — same logic for Skoda mysmob driving-range
  endpoint (``electricRange.distanceInKm`` + ``combustionRange.distanceInKm``
  + ``totalRangeInKm``).
- ``TestSensorGating`` — phantom-entity prevention: a pure EV must NOT
  get ``combustion_range_km``, a pure ICE must NOT get
  ``electric_range_km``.
"""

from __future__ import annotations




# ─────────────────────────────────────────────────────────────────────────────
# VehicleData fields
# ─────────────────────────────────────────────────────────────────────────────


class TestVehicleDataFields:
    def test_new_range_fields_default_to_none(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="WVGTEST123456")
        assert d.electric_range_km is None
        assert d.combustion_range_km is None
        assert d.total_range_km is None

    def test_to_dict_includes_new_fields(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(
            vin="VIN1",
            electric_range_km=45,
            combustion_range_km=520,
            total_range_km=565,
        )
        out = d.to_dict()
        assert out["electric_range_km"] == 45
        assert out["combustion_range_km"] == 520
        assert out["total_range_km"] == 565


# ─────────────────────────────────────────────────────────────────────────────
# VW EU parsing
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Skoda parsing — same fields
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Sensor gating — no phantom entities
# ─────────────────────────────────────────────────────────────────────────────


class TestSensorGating:
    """v1.10.0 (#94 acceptance) — pure EVs do not get combustion entity,
    pure ICE do not get electric entity, even if the ``condition`` flag
    might let them through."""

    def test_data_present_required_set_includes_three_new_keys(self):
        """Catches the case where someone removes a key from the gating
        set — would silently re-introduce phantom entities."""
        from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

        assert "electric_range_km" in _DATA_PRESENT_REQUIRED
        assert "combustion_range_km" in _DATA_PRESENT_REQUIRED
        assert "total_range_km" in _DATA_PRESENT_REQUIRED

    def test_sensor_descriptions_have_new_entries(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        keys = {desc.key for desc in SENSOR_DESCRIPTIONS}
        assert "electric_range_km" in keys
        assert "combustion_range_km" in keys
        assert "total_range_km" in keys

    def test_combustion_sensor_has_gas_station_icon(self):
        """Visual cue matters — combustion range must use the gas-station
        icon to be distinguishable from electric range at a glance."""
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        combustion = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "combustion_range_km"
        )
        assert combustion.icon == "mdi:gas-station"
        assert combustion.condition == "combustion"

    def test_electric_sensor_has_battery_icon(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        electric = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "electric_range_km"
        )
        assert electric.icon == "mdi:battery-charging-outline"
        assert electric.condition == "electric"

    def test_total_range_has_no_condition(self):
        """Total range is meaningful for any vehicle type that publishes
        it. The data-present gate handles the "didn't publish" case."""
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        total = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "total_range_km"
        )
        assert total.condition is None
