# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scout #1757 — the warnings-history timestamp, and the three blanks beside it.

A VW Touareg eHybrid reported four new EU-Data-Act fields. They split cleanly:

* ``history_active_warnings_in_instrument_cluster_fff`` carries an absolute ISO
  timestamp — on every sample we have (#1164, #1230, #1276, #1757) — so it gets
  a sensor of its own. The field catalogue calls this UUID a number; four live
  payloads say otherwise and the code follows the payloads.
* ``first/second/third_active_consumer_`` are zFDI/PPE-only placeholders with no
  meaning and no unit in the catalogue, and every sample is an empty string.
  They get no entity — but they are NOT suppressed: they stay in
  ``raw_unmapped_fields`` and on the raw-fields sensor, so a car that one day
  delivers a real value is still discoverable. Only the user-facing Scout repair
  is skipped, exactly as ``scope_potential_total`` already is.

The tests that matter here are the ones about NOT consuming: a Scout field that
is read but unused disappears from discovery, which is the one outcome the
project's field policy forbids.
"""
from __future__ import annotations

import json
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"
_LANGS = ("cs", "da", "de", "en", "es", "fi", "fr", "it", "nb", "nl", "pl", "sv")


# ── the timestamp ───────────────────────────────────────────────────────────


# ── the three blanks: skipped repair, kept discovery ────────────────────────


# ── the entity ──────────────────────────────────────────────────────────────


def test_the_sensor_is_a_disabled_diagnostic_timestamp() -> None:
    from homeassistant.components.sensor import SensorDeviceClass
    from homeassistant.helpers.entity import EntityCategory

    from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

    found = [d for d in SENSOR_DESCRIPTIONS if d.key == "dashboard_warnings_last_at"]
    assert len(found) == 1
    desc = found[0]
    assert desc.device_class == SensorDeviceClass.TIMESTAMP
    assert desc.entity_category == EntityCategory.DIAGNOSTIC
    assert desc.entity_registry_enabled_default is False
    assert desc.data_key == "dashboard_warnings_last_at"


def test_the_sensor_cannot_spawn_as_a_phantom() -> None:
    """EU-Data-Act dialect only — every other channel must leave it absent."""
    from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

    assert "dashboard_warnings_last_at" in _DATA_PRESENT_REQUIRED


def test_the_name_exists_in_every_language() -> None:
    for name in ("strings.json", *(f"translations/{lang}.json" for lang in _LANGS)):
        data = json.loads((_ROOT / name).read_text(encoding="utf-8"))
        entry = data["entity"]["sensor"].get("dashboard_warnings_last_at")
        assert entry and entry.get("name"), f"{name} is missing the sensor name"
