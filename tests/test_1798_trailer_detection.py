# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1798 / #1802 — trailer detection (``AAG_Anhaenger_erkannt``).

Two Audis report the trailer-hitch module's own verdict on whether something is
hooked up. Unlike the other Scout families, this one had no destination at all:
the data model carried no trailer field, so it is a genuinely new capability
rather than a spelling the mapper failed to ask for.

Both cars sample ``"kein_Anhaenger_erkannt "``, with the trailing space the
portal appends as a unit token even when the unit is empty. So the observed
value is the negative one, and the positive spelling has never been seen.

That decides the parsing. Only the two spellings of this one enum are believed
and anything else reads as unknown, which is the rule ``_hist_state`` already
applies to the door and boot states for a stated reason: folding an
unrecognised value into False would tell an owner that nothing is hooked up
when the car never said so. For a trailer that matters more than for a boot,
because people automate on it.
"""
from __future__ import annotations

from custom_components.mycupra_connect.cariad.models import VehicleData

class TestItReachesTheRestOfTheIntegration:

    def test_the_field_exists_on_a_bare_model(self):
        assert VehicleData(vin="X").trailer_connected is None

    def test_a_binary_sensor_is_declared_for_it(self):
        from custom_components.mycupra_connect.binary_sensor import (
            BINARY_DESCRIPTIONS,
            _DATA_PRESENT_REQUIRED,
        )

        keys = {d.key for d in BINARY_DESCRIPTIONS}
        assert "trailer_connected" in keys
        # gated, so a car that never reports it spawns no phantom entity
        assert "trailer_connected" in _DATA_PRESENT_REQUIRED

    def test_the_name_is_translated_everywhere(self):
        """HA does not fall back to English for a custom integration."""
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"
        paths = [root / "strings.json"] + sorted(
            (root / "translations").glob("*.json")
        )
        assert len(paths) >= 12
        missing = []
        for p in paths:
            data = json.loads(p.read_text(encoding="utf-8"))
            name = (
                data.get("entity", {})
                .get("binary_sensor", {})
                .get("trailer_connected", {})
                .get("name")
            )
            if not name:
                missing.append(p.name)
        assert not missing, missing
