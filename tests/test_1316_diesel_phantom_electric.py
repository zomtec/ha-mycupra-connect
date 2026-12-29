# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1316 (EcksteinU, VW T6.1 Kombi 2.0 TDI on the Nutzfahrzeuge EU-DA feed) —
a pure-combustion vehicle picked up a PHANTOM electric range and was mislabelled
hybrid.

The diagnostics showed a diesel Transporter (AdBlue 21500 km, fuel_level 80,
combustion_range 790, NO battery_soc, NO charging_state) reporting
``electric_range_km = 710`` and ``is_hybrid = True`` / ``has_battery = True``.

Root cause: the portal ships two range figures (a headline ``range`` plus the
primary-engine range, or a spurious secondary). The b14 range block mirrors one
of them onto ``electric_range_km`` when it is still None, and the b1/B3
drivetrain derivation then reads that phantom value as electric evidence →
has_battery → is_hybrid.

Fix: a combustion-only car (fuel present, no HV SoC, no charging, no secondary
engine range, no electric ``engine_type`` token) keeps ``electric_range_km``
None; the mislabelled range is reclaimed as the combustion range when that slot
is empty. BEV-safe — a BEV never reports a fuel reading.
"""
from __future__ import annotations



# ── cache carry-forward heal — an already-affected user's snapshot self-cleans ─
class TestPhantomCacheHeal:
    """A user who polled the diesel under the pre-fix build has a cached
    electric_range_km. The fixed mapper yields None, but electric_range_km is a
    carry-forward field, so reconcile would re-latch the phantom forever. The
    heal drops a cached electric range that contradicts the drivetrain."""

    def test_reconcile_drops_contradictory_cached_electric_range(self) -> None:
        from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

        previous = {  # what the pre-fix build left in .storage after one post-fix poll
            "electric_range_km": 710,
            "range_km": 710,
            "total_range_km": 710,
            "combustion_range_km": 790,
            "has_battery": False,   # fresh (fixed) value already won here
            "is_hybrid": False,
            "is_electric": False,
            "has_combustion": True,
        }
        fresh = {  # the fixed mapper's fresh poll — no electric range
            "electric_range_km": None,
            "range_km": 710,
            "combustion_range_km": 790,
            "has_battery": False,
            "is_hybrid": False,
            "is_electric": False,
            "has_combustion": True,
        }
        merged, _notes = reconcile(previous, fresh)
        assert merged.get("electric_range_km") is None
        assert merged.get("combustion_range_km") == 790

    def test_reconcile_keeps_real_ev_carried_electric_range(self) -> None:
        """Regression lock: a genuine EV's cached electric range (has_battery
        True) is still carried forward across a partial poll — the heal must not
        touch it."""
        from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

        previous = {
            "electric_range_km": 320,
            "has_battery": True,
            "is_electric": True,
            "is_hybrid": False,
            "has_combustion": False,
        }
        fresh = {"electric_range_km": None, "has_battery": True, "is_electric": True}
        merged, _notes = reconcile(previous, fresh)
        assert merged.get("electric_range_km") == 320
