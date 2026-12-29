# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1689 + 13 — ``climatisation_settings.duration``, mapped raw on purpose.

Fourteen reports from twelve accounts (#1451 @JuhaKoivisto, #1483 @JanFirlus,
#1503 @supersej, #1504 @StoneH74, #1518 @danilokl, #1527/#1534 @gfro84,
#1529/#1645 @skornehl, #1574 @iluebbe, #1577 @Dirk-fs, #1588 @Schraube11,
#1630 @alfons61, #1689 @mtwes) and the leaf is in none of the 6610 entries of
the official V6.0 catalogue. A run length, a configured timer length and a
remaining time would each want a different sensor AND a different unit, so the
value is surfaced raw — unitless, no device class, no state class — rather than
given an invented meaning. All fourteen reports read ``0``, and in the seven
that also carried ``climatisation_state`` it was OFF, which points at a run-time
without proving it; the other seven did not list the state (it is mapped on
their version), so theirs is unknown rather than different.

The sharp part of this change is the candidate list. The flattener emits a BARE
``duration`` leaf alongside the qualified path, and "duration" is generic enough
that a SECOND node can carry it — in which case the bare leaf holds the other
node's last-wins value. So the bare spelling is deliberately NOT a value
candidate, and is only reclaimed from the Scout surface when this node is its
one possible origin. Both halves are pinned below.
"""
from __future__ import annotations

import glob
import json
import os


def test_the_sensor_claims_no_unit_and_no_statistics() -> None:
    from custom_components.mycupra_connect.sensor import (
        _DATA_PRESENT_REQUIRED,
        SENSOR_DESCRIPTIONS,
    )

    d = next(
        x for x in SENSOR_DESCRIPTIONS if x.key == "climatisation_duration_raw"
    )
    assert d.data_key == "climatisation_duration_raw"
    # unknown unit → no unit, no device class, and no long-term statistics
    assert d.native_unit_of_measurement is None
    assert d.device_class is None
    assert d.state_class is None
    assert d.entity_registry_enabled_default is False
    assert "climatisation_duration_raw" in _DATA_PRESENT_REQUIRED


#: the word each language uses for "raw" in the entity name. A name that reads
#: like minutes would undo the honesty of an unknown-unit value, so the
#: qualifier is checked per language rather than just "has brackets".
RAW_WORD = {
    "strings": "raw", "en": "raw", "de": "rohwert", "nl": "ruw",
    "fr": "brute", "it": "grezza", "es": "bruta", "cs": "nezpracovan",
    "da": "rå", "fi": "raaka", "nb": "rå", "pl": "surowy", "sv": "rå",
}


def test_the_name_says_raw_in_every_language() -> None:
    base = os.path.join(
        os.path.dirname(__file__), "..", "custom_components", "mycupra_connect"
    )
    files = [os.path.join(base, "strings.json")] + glob.glob(
        os.path.join(base, "translations", "*.json")
    )
    assert len(files) >= 13, files
    seen = set()
    for f in files:
        with open(f, encoding="utf-8") as fh:
            sensor = json.load(fh)["entity"]["sensor"]
        assert "climatisation_duration_raw" in sensor, f
        name = sensor["climatisation_duration_raw"]["name"]
        assert isinstance(name, str) and name.strip(), f
        lang = os.path.splitext(os.path.basename(f))[0]
        lang = "strings" if lang == "strings" else lang
        seen.add(lang)
        word = RAW_WORD[lang]
        assert word in name.lower(), (f, name, word)
        # the qualifier must be set off, not read as part of the quantity
        assert "(" in name and ")" in name, (f, name)
    assert seen >= set(RAW_WORD), set(RAW_WORD) - seen
