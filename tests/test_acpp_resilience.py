# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""acpp (Audi plug&play dongle) resilience — 401 self-heal + poll cadence.

The acpp client is a standalone class (not a BaseClient), so it never inherited
the base 401→refresh path: a stale ~1h token 401'd every poll, raised APIError,
and flooded the Error Reporter (~20 repeated 401s, reported by Prash). Now it
refreshes-and-retries on 401 (rotating the refresh token), and a *persistent* 401
raises AuthenticationError so the coordinator fires one re-auth Repair instead of
spamming. It also polls hourly (the dongle only uploads after a drive).
"""
from __future__ import annotations





def test_acpp_polls_hourly_by_default():
    from custom_components.mycupra_connect.const import recommended_scan_interval
    assert recommended_scan_interval("audi_acpp") == 60      # dongle syncs on-drive
    assert recommended_scan_interval("skoda") == 30          # unchanged
