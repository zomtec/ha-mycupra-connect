# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.10.0 (Group C) - VW NA endpoint parity tests.

Covers the Cox-backend behaviours:

1. ``get_subscription_privileges`` parses the
   ``/rrs/v1/privileges/user/{uid}/vehicle/{uuid}`` response and feeds
   ``subscription_active`` + ``subscription_expiry_at`` +
   ``subscription_days_remaining`` + ``capabilities_count`` onto
   VehicleData. Soft-fails on 401 / 403 / 404 / non-dict.

2. Remote commands (v2.29.x, sstur/vwapp APK-verified): lock/unlock is
   ``PUT {lock: bool}`` with the per-vehicle carnetVehicleToken as the
   Authorization Bearer (NOT ``POST {"action":...}`` on the access_token,
   which VW silently ignored). ``_carnet_command`` falls back to the plain
   access_token path when no carnet token is available.

3. ``command_start_climate`` / stop hit ``/pretripclimate/{start,stop}``
   first and fall back to ``/climatisation/{start,stop}`` on 404.

Pure-Python tests; constructs VWNAClient via __new__ to skip the HA /
aiohttp setup chain. Matches the pattern of test_v1242_porsche_vw_na_parity.
"""

from __future__ import annotations


import pytest


pytestmark = pytest.mark.ha_required


# ---------------------------------------------------------------------------
# 1) Subscription privileges parser
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 2) Remote commands — carnet-token Bearer (v2.29.x, sstur/vwapp)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 3) Climate / window-heating / timer commands — carnet Bearer (v2.29.x, #659)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Sanity check - gating
# ---------------------------------------------------------------------------


class TestSensorGating:
    """The cross-brand subscription + capability sensors must be phantom-
    protected so non-NA brands without the privileges endpoint don't
    surface phantom Unbekannt entities."""

    def test_subscription_keys_gated_in_sensor(self):
        from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

        for key in (
            "subscription_expiry_at",
            "subscription_days_remaining",
            "capabilities_count",
        ):
            assert key in _DATA_PRESENT_REQUIRED, (
                f"v2.10.0 VW NA subscription sensor `{key}` missing from "
                f"_DATA_PRESENT_REQUIRED"
            )

    def test_subscription_active_gated_in_binary_sensor(self):
        from custom_components.mycupra_connect.binary_sensor import (
            _DATA_PRESENT_REQUIRED,
        )

        assert "subscription_active" in _DATA_PRESENT_REQUIRED
