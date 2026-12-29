# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""b12 — #1340 (@cyrano330) follow-up fixes.

1. Repair-routing: an EU Audi whose IDK + portal logins BOTH succeed but whose
   portal then 401s on vehicle enumeration (even after a re-login) must surface
   the ``data_act_session_expired`` repair, NOT ``invalid_credentials`` — the
   password is provably fine. A distinct ``PortalSessionExpiredError`` carries
   that case; it is raised only on the SECOND enumeration 401 (reachable only
   after a successful login), and routed as a soft (retrying) setup error.

2. Diagnostics no longer 500 when the entry is in setup_error: the handler
   dereferenced the coordinator (entry.runtime_data), which is None before setup
   completes — exactly when the download is most useful. It now returns a
   redacted partial (config + note) instead.
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock




# ── the distinct exception ───────────────────────────────────────────────────

# ── the session-expired case bypasses the generic ValueError repair route ────

# ── vw_eu enumeration retry raises the distinct exception on the 2nd 401 ──────

# ── diagnostics guard on setup_error (runtime_data is None) ───────────────────

def test_diagnostics_returns_partial_when_setup_incomplete() -> None:
    from custom_components.mycupra_connect.diagnostics import (
        async_get_config_entry_diagnostics,
    )
    hass = MagicMock()
    entry = MagicMock()
    entry.runtime_data = None  # setup never completed
    entry.data = {"brand": "audi", "username": "me@example.com", "password": "secret"}
    entry.options = {}
    entry.state = "setup_error"

    result = asyncio.run(async_get_config_entry_diagnostics(hass, entry))

    assert "note" in result
    assert "config" in result
    assert result["entry_state"] == "setup_error"
    # secrets stay redacted even on the partial path (reuses _scrub)
    assert result["config"].get("password") != "secret"
