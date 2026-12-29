# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.23.1 — on a single-energy car the range family collapses to one value, so
the redundant combustion_range_km is gated off there (hybrids keep it)."""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock


def _built_keys(vehicle: dict) -> set[str]:
    """Run sensor.async_setup_entry for one vehicle and return the sensor keys.

    Mirrors the pattern in tests/test_entities.py — a mock coordinator + a
    capturing async_add_entities.
    """
    from custom_components.mycupra_connect import sensor as sensor_mod

    coord = MagicMock()
    coord.is_read_only = MagicMock(return_value=False)
    coord.data = {"VINX": vehicle}
    coord.vehicles = coord.data
    coord.entry = MagicMock()
    coord.entry.data = {"brand": "cupra"}
    entry = MagicMock()
    entry.runtime_data = coord
    added: list = []

    def _collect(entities, **kw):
        added.extend(entities)

    asyncio.run(sensor_mod.async_setup_entry(MagicMock(), entry, _collect))
    return {
        e.entity_description.key
        for e in added
        if hasattr(e, "entity_description")
    }


_COMBUSTION = {
    "vin": "VINX", "has_battery": False, "has_combustion": True,
    "range_km": 890, "combustion_range_km": 890,
}
_HYBRID = {
    "vin": "VINX", "has_battery": True, "has_combustion": True,
    "range_km": 60, "combustion_range_km": 500,
    "electric_range_km": 60,
}


def test_single_energy_car_hides_redundant_range_sensors() -> None:
    keys = _built_keys(_COMBUSTION)
    assert "range_km" in keys  # the single headline stays
    assert "combustion_range_km" not in keys  # equals range_km → hidden


def test_hybrid_keeps_every_range() -> None:
    keys = _built_keys(_HYBRID)
    assert "range_km" in keys
    assert "combustion_range_km" in keys
