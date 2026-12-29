# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1310 (indigomejor) — three Škoda data-quality fixes from his v4.5.0 findings.

1. The account-level "latest fill-up" (no VIN) bled an old session from a previous
   car onto a brand-new one — a 2024 fill-up on a 2026 car. Suppress an implausibly
   old (>1 year) latest fill-up.
2. Service reminders the owner never configured came back as the raw sentinel
   "NOT_SET" — a truthy string automations mistake for a real reading. Drop it.
3. Fields that come and go with a richer/leaner payload but don't actually change
   (equipment count, the last fill-up) flapped to "unknown"; carry them forward.
"""
from __future__ import annotations


from custom_components.mycupra_connect.cariad.vehicle_cache import (
    CARRY_FORWARD_FIELDS,
    reconcile,
)

# ── 1. fill-up staleness ────────────────────────────────────────────────────

# ── 2. NOT_SET reminder sentinel ────────────────────────────────────────────

# ── 3. carry-forward ────────────────────────────────────────────────────────

def test_equipment_count_is_carried_forward_but_not_fill_up() -> None:
    # equipment_count is stable → carry forward. The last-fill-up fields are NOT:
    # carrying them would resurrect a session that staleness-suppression dropped.
    assert "equipment_count" in CARRY_FORWARD_FIELDS
    assert "last_refuel_at" not in CARRY_FORWARD_FIELDS
    assert "last_refuel_station" not in CARRY_FORWARD_FIELDS


def test_reconcile_holds_equipment_count_but_not_fill_up() -> None:
    prev = {"equipment_count": 9, "last_refuel_at": "2026-08-29T10:00:00Z"}
    fresh = {"battery_soc": 80}  # this poll omitted both
    out, _disc = reconcile(prev, fresh)
    assert out["equipment_count"] == 9  # held, not blanked to unknown
    # the fill-up is NOT resurrected — carry-forward must not defeat staleness
    assert out.get("last_refuel_at") is None


def test_lifetime_fields_are_carried_forward() -> None:
    # #1310 — the full lifetime_* aggregate set is cumulative long-term telemetry.
    for k in (
        "lifetime_distance_km", "lifetime_avg_speed_kmh", "lifetime_travel_time_min",
        "lifetime_avg_fuel_consumption_l_100km",
        "lifetime_avg_electric_consumption_kwh_100km",
        "lifetime_zero_emission_km",
    ):
        assert k in CARRY_FORWARD_FIELDS


def test_reconcile_holds_lifetime_when_a_poll_omits_it() -> None:
    # a partial poll (e.g. a Škoda EU-DA drop without the aggregate block) must not
    # blank the lifetime sensors to "unknown".
    prev = {"lifetime_distance_km": 42000.0, "lifetime_avg_speed_kmh": 48.0}
    fresh = {"battery_soc": 80}
    out, _disc = reconcile(prev, fresh)
    assert out["lifetime_distance_km"] == 42000.0
    assert out["lifetime_avg_speed_kmh"] == 48.0


def test_reconcile_lets_a_lifetime_reset_through() -> None:
    # a genuine owner reset ships a fresh non-None (lower/zero) value, which must
    # win over the carried one — carry-forward only fills a None.
    prev = {"lifetime_distance_km": 42000.0}
    fresh = {"lifetime_distance_km": 0.0}
    out, _disc = reconcile(prev, fresh)
    assert out["lifetime_distance_km"] == 0.0
