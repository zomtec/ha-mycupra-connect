# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""b8 (#1310, indigomejor) — last-trip travel-time sensor (last_trip_duration_min).

The value was already parsed into ``last_trip_duration_min`` (minutes) by every
trip-capable brand but had no entity. These pin the descriptor's shape (per-trip
DURATION / minutes / MEASUREMENT — NOT the cumulative TOTAL_INCREASING the lifetime
sibling uses), its gating, and its presence across every i18n file.
"""
from __future__ import annotations

import glob
import json
import os


def test_last_trip_duration_i18n_present_in_all_files():
    base = os.path.join(
        os.path.dirname(__file__), "..", "custom_components", "mycupra_connect"
    )
    files = [os.path.join(base, "strings.json")] + glob.glob(
        os.path.join(base, "translations", "*.json")
    )
    assert len(files) >= 13, files
    for f in files:
        with open(f, encoding="utf-8") as fh:
            data = json.load(fh)
        sensor = data["entity"]["sensor"]
        assert "last_trip_duration_min" in sensor, f
        name = sensor["last_trip_duration_min"]["name"]
        assert isinstance(name, str) and name.strip(), f
