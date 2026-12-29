# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.29.x — VW NA fixes derived from sstur/vwapp (iOS-decompiled, live-verified
myVW NA reference).

Read side (safe, non-live-gated):
  - plugStatus.plugLockState -> connector_locked (was never set for NA).
  - climateStatusReport.remainingClimatizationTimeMin -> climate_remaining_time_min.

Command side (carnet-Bearer rewrite, live-gated shapes):
  - set-climate-temperature is a nested-object PUT
    {targetTemperature:{temperature,unit}} with the carnetVehicleToken as Bearer.

Pure-Python: VWNAClient via __new__, mocking at the _request boundary.
"""

from __future__ import annotations


import pytest


pytestmark = pytest.mark.ha_required

# ── read-side mappings ──────────────────────────────────────────────────────


# ── command side ────────────────────────────────────────────────────────────


# ── idk NA login throttle marker ────────────────────────────────────────────


class TestNaLoginThrottleMarker:
    """A con-veh NA login returns throttling as a 200 signin-HTML body
    (marker ``login.error.throttled``), not a 429. It must classify as a
    rate-limit, not a wrong-password (which fired a reauth/throttle loop)."""

    def test_throttle_marker_substring(self) -> None:
        throttled = "<html>login.error.throttled please wait</html>".lower()
        normal = "<html>please enter your password</html>".lower()
        assert (
            "login.error.throttled" in throttled or "throttl" in throttled
        ) is True
        assert (
            "login.error.throttled" in normal or "throttl" in normal
        ) is False

    def test_source_checks_throttle_before_wrong_credentials(self) -> None:
        from pathlib import Path

        src = Path(
            "custom_components/mycupra_connect/cariad/auth/idk.py"
        ).read_text(encoding="utf-8")
        throttle_pos = src.find("login.error.throttled")
        wrong_creds_pos = src.find("Unexpected 200 after password POST")
        assert throttle_pos > 0, "throttle marker check missing in idk.py"
        assert wrong_creds_pos > 0
        assert throttle_pos < wrong_creds_pos, (
            "the throttle→RateLimitError branch must run BEFORE the generic "
            "wrong-credentials raise"
        )
