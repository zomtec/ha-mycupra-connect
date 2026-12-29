# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.23.3 — remaining sweep fixes (triaged + adversarially verified).

- vw_na garage enumeration: robust recursive VIN walk (#503/#659, vrouleau CA)
  finds a vehicle dict under any nesting, replacing the rigid data.data.vehicles
  path that returned empty for per-region CA shapes.
- select.py gains the read-only guard (it sends a charge-mode command).
- Six duplicate diagnostic sensors demoted to disabled-by-default (kept, not
  deleted): charge_max_ac_setting/ampere, hv_battery_min/max_temperature_c,
  battery_care_mode_active, energy_flow_active.
- Fixed Audi/VW render viewpoints wired to a translation_key (were the hardcoded
  German "Seitenprofil groß" leaking into non-German HA).
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

from custom_components.mycupra_connect.binary_sensor import BINARY_DESCRIPTIONS
from custom_components.mycupra_connect.image import _RENDER_TKEYS
from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS


# ── vw_na robust recursive garage walk ───────────────────────────────────────

# ── select.py read-only guard ────────────────────────────────────────────────

def test_select_setup_skipped_when_read_only() -> None:
    from custom_components.mycupra_connect.select import async_setup_entry
    coord = MagicMock()
    coord.is_read_only = MagicMock(return_value=True)
    entry = MagicMock()
    entry.runtime_data = coord
    added: list = []
    asyncio.run(async_setup_entry(MagicMock(), entry, added.extend))
    assert added == []  # charge-mode select sends a command → skipped


# ── dedup demotes (kept, disabled-by-default) ────────────────────────────────

def test_duplicate_sensors_disabled_by_default() -> None:
    demoted = {
        "charge_max_ac_setting", "charge_max_ac_ampere",
        "hv_battery_min_temperature_c", "hv_battery_max_temperature_c",
    }
    by_key = {d.key: d for d in SENSOR_DESCRIPTIONS}
    for k in demoted:
        assert k in by_key, f"{k} was deleted (should be demoted, not removed)"
        assert by_key[k].entity_registry_enabled_default is False, k


def test_duplicate_binary_sensors_disabled_by_default() -> None:
    by_key = {d.key: d for d in BINARY_DESCRIPTIONS}
    for k in ("battery_care_mode_active", "energy_flow_active"):
        assert k in by_key, f"{k} was deleted"
        assert by_key[k].entity_registry_enabled_default is False, k


# ── image render viewpoints wired to translation_key ─────────────────────────

def test_render_catalog_keys_have_translation_keys() -> None:
    # the 7 fixed Audi/VW GraphQL viewpoints are the ones that leaked German.
    assert _RENDER_TKEYS == {
        "render_side_lg", "render_angle_lg", "render_medium",
        "render_side_sm", "render_small", "render_icon", "render_angle_hd",
    }
