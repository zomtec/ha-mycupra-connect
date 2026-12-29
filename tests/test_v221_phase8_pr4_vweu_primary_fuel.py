# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.2.1 Phase 8 PR #4 — VW EU/Audi primary_engine_fuel_level_pct mirror.

Pure cross-brand expansion. Skoda has `primary_engine_fuel_level_pct`
from `driving-range.primaryEngineRange.currentFuelLevelInPercent`
(Phase 8 PR #1 today). This PR adds the VW EU/Audi parser hook
using the existing per-engine walker pattern from PR #2.

Walker now assigns BOTH:
- `primary_engine_fuel_level_pct` when primary engine is combustion
  (Golf 7 GTE older firmware: primary=gasoline; modern ICE-only cars)
- `secondary_engine_fuel_level_pct` when secondary engine is
  combustion (modern PHEV: primary=electric, secondary=gasoline)

This unifies the engine-fuel-level coverage across all Cariad-BFF
brands without speculation. Audi inherits via class inheritance.

"Now we have one walker doing the job of two. Just like Penny on
date night with two text conversations."
— Sheldon Cooper, on consolidated parser logic
"""

from __future__ import annotations


class TestModelFieldExists:
    """The field was added in Phase 8 PR #1 (Skoda). VW EU/Audi
    expansion uses the same dataclass field — pure cross-brand."""

    def test_field_exists(self) -> None:
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="X")
        assert hasattr(d, "primary_engine_fuel_level_pct")
