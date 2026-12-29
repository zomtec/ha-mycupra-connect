# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v4.7.11 (#1421 @skornehl) — EU-Data-Act "ErrorReason" leaf.

The Scout filed a single-UUID leaf ``eu_data_act.ErrorReason`` (dict UUID
b477dd84, type number, cluster "All Data") with a sample value of "13". The dict
documents no enum, so we surface the RAW code and drop the "0"/"0.0"/"#0"
no-error sentinels exactly the way ``charging_error_code`` does. Mapping the leaf
also consumes it, so it stops re-surfacing on the Scout every poll.
"""
from __future__ import annotations

import json
from pathlib import Path



_ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"
_LANGS = ("cs", "da", "de", "en", "es", "fi", "fr", "it", "nb", "nl", "pl", "sv")


def test_1421_name_present_in_all_13_string_files() -> None:
    strings = json.loads((_ROOT / "strings.json").read_text(encoding="utf-8"))
    assert strings["entity"]["sensor"]["error_reason"]["name"]
    for lang in _LANGS:
        data = json.loads(
            (_ROOT / "translations" / f"{lang}.json").read_text(encoding="utf-8")
        )
        assert data["entity"]["sensor"]["error_reason"]["name"], lang
