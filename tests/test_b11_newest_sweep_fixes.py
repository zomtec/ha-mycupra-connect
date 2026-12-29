# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""b11 — fixes from the newest-comments deep sweep.

#1343 (@n300home) — Skoda cars that return NO charging-profiles never populate
``max_charging_current`` (the charge-current select's usual source), so the
"Max. Ladestrom" select showed Unknown even though the plain charging settings
carry the MAXIMUM/REDUCED enum (``maxChargeCurrentAc``). The select now falls
back to that enum, captured into ``VehicleData.max_charge_current_enum``.
"""
from __future__ import annotations

from dataclasses import asdict

from custom_components.mycupra_connect.cariad.models import VehicleData


# ── #1343: the new field is real and is emitted into the vehicle dict ────────

def test_vehicledata_carries_enum_field_and_emits_it() -> None:
    d = VehicleData(vin="VINX", max_charge_current_enum="MAXIMUM")
    assert d.max_charge_current_enum == "MAXIMUM"
    # to_dict()/asdict emits every field → the select can read it off the dict.
    assert asdict(d)["max_charge_current_enum"] == "MAXIMUM"


def test_vehicledata_enum_defaults_none() -> None:
    assert VehicleData(vin="VINX").max_charge_current_enum is None


# ── #1343: the Skoda select falls back to the enum when no profiles exist ────
