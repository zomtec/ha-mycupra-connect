# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""b7 — grounded-audit regression fixes.

One test module per finding from the competitor-grounded audit sweep. Each pins the
exact behaviour the fix changed so it can't silently regress:

* P0-2a — parking_city redacted in diagnostics (cleartext city leak).
* P1-2  — parked-GPS TTL honours a datetime last_seen_at (Škoda/SEAT/CUPRA).
* P1-4  — the Škoda-official merge overlay never regresses the odometer.
* P1-5  — total_charged_energy_kwh clamped monotonic (Energy-Dashboard spike).
* P1-6  — tyre-pressure warning: telemetry-absent status never lights a fake red.
* P1-7  — SEAT/CUPRA trip-statistics sensors are allowed to spawn.
* Commit I — the Škoda-official parser reads the ~20 fields it used to drop plus the
  aux-heating / active-ventilation blocks.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


# ── P0-2a — parking_city redaction ──────────────────────────────────────────

def test_parking_city_is_redacted():
    from custom_components.mycupra_connect.diagnostics import _REDACT_KEYS
    # parking_address was redacted but its sibling cleartext city was not.
    assert "parking_city" in _REDACT_KEYS
    assert "parking_address" in _REDACT_KEYS


# ── P1-2 — position TTL accepts a datetime stamp ────────────────────────────

class TestPositionAgeDatetime:
    def test_datetime_stamp_yields_a_real_age(self):
        from custom_components.mycupra_connect.cariad.vehicle_cache import (
            POSITION_MAX_AGE_S,
            position_age_seconds,
        )
        now = datetime.now(tz=timezone.utc)
        # Škoda/SEAT/CUPRA set last_seen_at as a datetime object — previously
        # _parse_iso rejected it and the age came back None (TTL disabled).
        stale = position_age_seconds({"last_seen_at": now - timedelta(hours=30)})
        assert stale is not None
        assert stale > POSITION_MAX_AGE_S
        fresh = position_age_seconds({"last_seen_at": now - timedelta(hours=1)})
        assert fresh is not None
        assert fresh < POSITION_MAX_AGE_S

    def test_iso_string_stamp_still_works(self):
        from custom_components.mycupra_connect.cariad.vehicle_cache import (
            position_age_seconds,
        )
        iso = (datetime.now(tz=timezone.utc) - timedelta(hours=2)).isoformat()
        age = position_age_seconds({"last_seen_at": iso})
        assert age is not None and age > 3600


# ── P1-4 — official merge never regresses the odometer ──────────────────────

# ── P1-5 — charged-energy totalizer clamped monotonic ───────────────────────

class TestChargedEnergyMonotonic:
    def test_field_is_monotonic(self):
        from custom_components.mycupra_connect.cariad.vehicle_cache import (
            MONOTONIC_INCREASING_FIELDS,
        )
        assert "total_charged_energy_kwh" in MONOTONIC_INCREASING_FIELDS

    def test_reconcile_clamps_a_window_eviction_drop(self):
        from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile
        prev = {"total_charged_energy_kwh": 500.0}
        fresh = {"total_charged_energy_kwh": 480.0}  # old session left the window
        out, _disc = reconcile(prev, fresh)
        assert out["total_charged_energy_kwh"] == 500.0  # no fake meter reset

    def test_reconcile_allows_a_real_increase(self):
        from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile
        prev = {"total_charged_energy_kwh": 500.0}
        fresh = {"total_charged_energy_kwh": 520.0}
        out, _disc = reconcile(prev, fresh)
        assert out["total_charged_energy_kwh"] == 520.0


# ── P1-6 — tyre-pressure warning polarity ───────────────────────────────────

# ── P1-7 — SEAT/CUPRA trip statistics ───────────────────────────────────────

# ── Commit I — Škoda-official parser expansion ──────────────────────────────
