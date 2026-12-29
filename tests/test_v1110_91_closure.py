# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The day-count sensors for service and oil change (#91)."""

from __future__ import annotations



# ─────────────────────────────────────────────────────────────────────────────
# Sensor / binary_sensor registration
# ─────────────────────────────────────────────────────────────────────────────


class TestSensorRegistration:

    def test_service_days_sensor_uses_days_unit(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "service_due_in_days")
        assert desc.native_unit_of_measurement == "d"
        assert desc.entity_category.value == "diagnostic"

    def test_oil_service_days_combustion_only(self):
        """Only ICE / hybrid vehicles get the oil-service entity."""
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "oil_service_due_in_days"
        )
        assert desc.condition == "combustion"
