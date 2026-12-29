# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A2 — per-field provenance: every reading knows which channel produced it.

``field_sources`` records {field_name: channel} for every field that carries a
value.
"""
from __future__ import annotations

from custom_components.mycupra_connect.cariad._channel_merge import annotate_provenance
from custom_components.mycupra_connect.cariad.models import VehicleData


def test_annotate_gives_single_channel_car_its_provenance() -> None:
    d = annotate_provenance("companion_adb", VehicleData(vin="V", battery_soc=55))
    assert d.field_sources == {"battery_soc": "companion_adb"}
    assert d.source_channel == "companion_adb"


def test_annotate_skips_fields_without_a_value() -> None:
    d = annotate_provenance("companion_adb", VehicleData(vin="V", battery_soc=55))
    assert "fuel_level" not in d.field_sources


def test_annotate_leaves_drivetrain_flags_alone() -> None:
    d = VehicleData(vin="V", battery_soc=55)
    before = (d.has_battery, d.has_combustion, d.is_hybrid)
    annotate_provenance("companion_adb", d)
    assert (d.has_battery, d.has_combustion, d.is_hybrid) == before


def test_annotate_touches_no_reading() -> None:
    d = VehicleData(vin="V", battery_soc=55, fuel_level=80, odometer_km=1234)
    annotate_provenance("companion_adb", d)
    assert (d.battery_soc, d.fuel_level, d.odometer_km) == (55, 80, 1234)


def test_annotate_empty_snapshot_claims_nothing() -> None:
    # A car that produced no data must not be labelled as if it had.
    d = annotate_provenance("companion_adb", VehicleData(vin="V"))
    assert d.field_sources == {}
    assert d.source_channel is None


def test_annotate_does_not_attribute_its_own_bookkeeping() -> None:
    d = annotate_provenance("companion_adb", VehicleData(vin="V", battery_soc=55))
    for bookkeeping in ("vin", "source_channel", "field_sources"):
        assert bookkeeping not in d.field_sources
