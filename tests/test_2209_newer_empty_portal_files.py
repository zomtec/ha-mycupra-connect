# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2209 — how many empty portal files are newer than the one that was read.

``*_no_content_found.zip`` placeholders are dropped before the ranking, so a
real file counts as the newest even when the portal has listed newer empty
ones. The connector now counts those placeholders (by ``createdOn``) against
the file it read and exposes the count as a diagnostic. Health and values are
unchanged.
"""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import EntityCategory

from custom_components.mycupra_connect.entity_base import _CONNECTION_STATUS_KEYS
from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED, SENSOR_DESCRIPTIONS

KEY = "newer_empty_portal_files"
_ROOT = Path(__file__).parent.parent / "custom_components" / "mycupra_connect"


# ── exposure ─────────────────────────────────────────────────────────────────


def test_the_sensor_is_a_gated_measurement_diagnostic() -> None:
    desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == KEY)
    assert desc.data_key == KEY
    assert desc.translation_key == KEY
    assert desc.entity_category is EntityCategory.DIAGNOSTIC
    assert desc.state_class is SensorStateClass.MEASUREMENT
    assert desc.native_unit_of_measurement is None
    assert KEY in _DATA_PRESENT_REQUIRED


def test_it_stays_available_while_the_poll_fails() -> None:
    assert KEY in _CONNECTION_STATUS_KEYS


def test_every_language_names_it() -> None:
    files = [_ROOT / "strings.json", *sorted((_ROOT / "translations").glob("*.json"))]
    assert len(files) == 13
    for f in files:
        name = json.loads(f.read_text(encoding="utf-8"))["entity"]["sensor"][KEY]["name"]
        assert name.strip(), f.name


# ── a later poll that lists only placeholders ────────────────────────────────


# ── every path of the CURRENT poll sets the count ────────────────────────────
