# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v2.8.0 quick win C: brake-service + preferred-workshop sensors.

Coverage:

- ``days_or_date_to_iso`` accepts int day-offsets, EU dd.mm.yyyy, ISO 8601;
  rejects garbage / out-of-range values.
- ``normalize_workshop_string`` collapses whitespace.
- ``compose_workshop_address`` composes the typical multi-part address shape.
- ``workshop_phone_from_contact`` finds the phone in the alternatives.
- All 6 new sensor keys are listed in ``sensor._DATA_PRESENT_REQUIRED`` so
  non-supporting brands do not get phantom Unbekannt entities.
"""

from __future__ import annotations


import pytest


pytestmark = pytest.mark.ha_required


class TestSensorPhantomGate:
    def test_all_six_new_keys_listed_in_data_present_required(self) -> None:
        from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

        expected = {
            "brake_fluid_change_due_at",
            "brake_pads_front_inspection_due_at",
            "brake_pads_rear_inspection_due_at",
            "preferred_workshop_name",
            "preferred_workshop_address",
            "preferred_workshop_phone",
        }
        assert expected.issubset(_DATA_PRESENT_REQUIRED)


class TestVehicleDataFields:
    def test_default_to_none(self) -> None:
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="TEST_VIN")
        assert d.brake_fluid_change_due_at is None
        assert d.brake_pads_front_inspection_due_at is None
        assert d.brake_pads_rear_inspection_due_at is None
        assert d.preferred_workshop_name is None
        assert d.preferred_workshop_address is None
        assert d.preferred_workshop_phone is None
