# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#966 (Arno-MA-73, v3.2.3 re-test) — persist vw.de cookies after EVERY read.

The v3.2.3 cookie-twin fold stopped the set from doubling, but the SSO session
still died ~93 s after persist. Arno pinned it: the persist ran at arm (after the
first silent refresh) but the setup-time "immediate full read" rotated the SSO
cookie ~3.5 s later on a path the post-loop persist never reached, so the entry
kept the pre-second-refresh snapshot and the next restart replayed a superseded
cookie. Fix: ``_merge_supplementary`` persists the rotated cookies after every
successful supplementary read (idempotent equality guard keeps it cheap).
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock


def _coord(readers_return):
    from custom_components.mycupra_connect import coordinator as coord_mod

    c = coord_mod.VagConnectCoordinator.__new__(coord_mod.VagConnectCoordinator)
    c._cariad_client = MagicMock()
    c._cariad_client.supplementary_readers = MagicMock(return_value=readers_return)
    c._primary_channel_name = MagicMock(return_value="eu_data_act")
    c._persist_supplementary_cookies = MagicMock()
    return c


def test_no_persist_when_no_supplementary_channel(monkeypatch):
    from custom_components.mycupra_connect.cariad import _channel_merge as cm

    monkeypatch.setattr(cm, "annotate_provenance", lambda name, primary: primary)

    c = _coord([])  # no supplier for this VIN -> nothing rotated
    asyncio.run(c._merge_supplementary("VIN", {"battery_soc": 50}))
    c._persist_supplementary_cookies.assert_not_called()
