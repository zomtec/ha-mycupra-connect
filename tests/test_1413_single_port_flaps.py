# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1413 (Audi e-tron GT, hietaki) — a single-charge-port car emits the flap /
plug states as BARE leaves (flap_state / flap_lock_state / flap_error_state =
cluster Vehicle Access; plug_lock_state = Charging) with no charging_plug1_ /
plug2_ prefix. Only the prefixed variants were wired, so the bare names
re-reported to the Vehicle Data Scout every poll. They now map onto their own
sensors and leave the raw/Scout surface; the prefixed twins keep working.
"""
from __future__ import annotations

import json
from pathlib import Path


_BARE = ("flap_state", "flap_lock_state", "flap_error_state", "plug_lock_state")


_COMP = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"
_LANGS = ("cs", "da", "de", "en", "es", "fi", "fr", "it", "nb", "nl", "pl", "sv")

_EXPECT_EN = {
    "flap_state": "Charge/Fuel Flap",
    "flap_lock_state": "Flap Lock",
    "flap_error_state": "Flap Error State",
    "plug_lock_state": "Charging Plug Lock",
}
_EXPECT_DE = {
    "flap_state": "Tank-/Ladeklappe",
    "flap_lock_state": "Klappenverriegelung",
    "flap_error_state": "Klappen-Fehlerstatus",
    "plug_lock_state": "Ladestecker-Verriegelung",
}


def _sensor_names(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["entity"]["sensor"]


def test_names_present_in_all_thirteen_string_files() -> None:
    files = [_COMP / "strings.json"] + [
        _COMP / "translations" / f"{lang}.json" for lang in _LANGS
    ]
    assert len(files) == 13
    for path in files:
        ent = _sensor_names(path)
        for key in _BARE:
            assert key in ent, f"{key} missing in {path.name}"
            name = ent[key]["name"]
            assert name and "SoC" not in name


def test_english_and_german_names_match_brief() -> None:
    en = _sensor_names(_COMP / "strings.json")
    de = _sensor_names(_COMP / "translations" / "de.json")
    for key, val in _EXPECT_EN.items():
        assert en[key]["name"] == val
    for key, val in _EXPECT_DE.items():
        assert de[key]["name"] == val
