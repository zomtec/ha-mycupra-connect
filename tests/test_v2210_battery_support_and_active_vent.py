# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.21.0 — map the MEB/PPE 12V ``batterySupport`` state and the
``activeVentilationStatus`` container spelling that a wave of Scout issues
surfaced (#832 et al.; #845/#856/#859). Both were interim-silenced/too-shallow;
now mapped so they stop flooding the Vehicle Data Scout AND surface real data.
"""

from __future__ import annotations

from pathlib import Path


def test_battery_support_sensor_registered_and_phantom_protected() -> None:
    from custom_components.mycupra_connect.sensor import (
        _DATA_PRESENT_REQUIRED,
        SENSOR_DESCRIPTIONS,
    )
    keys = {d.key for d in SENSOR_DESCRIPTIONS}
    assert "battery_support_state" in keys
    # Must be phantom-protected so it never spawns on non-MEB cars.
    assert "battery_support_state" in _DATA_PRESENT_REQUIRED


def test_battery_support_translation_in_all_locales() -> None:
    trans = Path("custom_components/mycupra_connect/translations")
    for f in trans.glob("*.json"):
        assert '"battery_support_state"' in f.read_text(encoding="utf-8"), f.name
