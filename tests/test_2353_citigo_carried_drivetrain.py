# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile


@pytest.mark.parametrize(
    "fresh",
    [
        {"model": "Citigo", "has_combustion": True},
        {"model": "Superb iV", "has_combustion": True, "has_battery": True},
        {"model": None, "has_battery": True},
        {"model": "Citigo-e", "has_battery": True},
        {"model": "Citigo-e", "is_electric": True, "has_combustion": True},
        {"model": "Citigo-e", "is_electric": True, "is_hybrid": True},
        {"model": "Citigo-e", "is_electric": True,
         "field_sources": {"model": "skoda_official"}},
        {"model": "Citigo-e", "is_electric": True, "combustion_range_km": 0},
    ],
)
def test_fuel_kept_when_identity_is_unclear_or_current_data_conflicts(fresh):
    out, _ = reconcile({"fuel_level": 28}, fresh)
    assert out["fuel_level"] == 28
    assert out["has_combustion"] is True
