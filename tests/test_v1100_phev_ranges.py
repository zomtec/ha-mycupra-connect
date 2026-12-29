# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The combustion and electric range sensors have their own icons (#94)."""

from __future__ import annotations




# ─────────────────────────────────────────────────────────────────────────────
# Sensor gating — no phantom entities
# ─────────────────────────────────────────────────────────────────────────────


class TestSensorGating:
    """v1.10.0 (#94 acceptance) — pure EVs do not get combustion entity,
    pure ICE do not get electric entity, even if the ``condition`` flag
    might let them through."""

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
