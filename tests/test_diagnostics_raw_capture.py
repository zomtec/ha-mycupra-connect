# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v3.0.0 — the raw brand API responses go into the diagnostics download so a
reporter's one-click "Download diagnostics" carries exactly what grounds a new
feature. That download gets attached to PUBLIC issues, so the raw redactor
(_scrub_raw) must let NOTHING sensitive through. These tests are the safety net.

Everything here is synthetic — never put a real VIN / token / GPS in a test.
"""
from __future__ import annotations

import json

from custom_components.mycupra_connect.diagnostics import _scrub

def test_vin_as_a_dict_key_is_masked_scrub() -> None:
    """Same leak, the non-raw ``_scrub`` path (config-entry data)."""
    data = {"data_act_identifiers": {"WVWZZZSYNTHET0001": {"seen": 1}}}
    assert "WVWZZZSYNTHET0001" not in json.dumps(_scrub(data))
