# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1286 — the Škoda official public-API key is a credential and MUST be redacted.

It leaked in PLAINTEXT in the diagnostics download users attach to public issues
(a real ``msk_…`` key was exposed): neither the single manual key
(``skoda_official_api_key``) nor the auto-enrolled per-VIN map
(``skoda_official_keys``, ``{VIN: {key, id, validUntil}}``) was in the redaction set.
"""
from __future__ import annotations

from custom_components.mycupra_connect.diagnostics import _scrub

def test_empty_official_key_stays_visibly_empty():
    # an unset key must not read as a fake redaction (triage needs the truth)
    out = _scrub({"skoda_official_api_key": ""})
    assert out["skoda_official_api_key"] == ""
