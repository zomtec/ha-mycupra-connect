# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.29.x — three grounded EU-Data-Act / OLA fixes:

1. Empty-ZIP clobber in the MANUAL-REFRESH write path (coordinator
   ``_async_update_data``) — the residual third member of the #702
   ``self.vehicles`` clobber family. A no-data portal result must keep
   last-known-good VISIBLE, not overwrite SoC/odometer with blanks.
2. UUID last-resort fallback for SoC / range / odometer in the EU-Data-Act
   mapper, grounded in openWB's ``vweuda`` catalogue — resolves portal-only
   cars whose value is keyed ONLY by content-UUID, without out-competing a
   real name match.
3. OLA 403 detection keyed on the numeric status, not a substring of
   ``str(exc)`` (which embeds the body + URL) — a non-403 whose body merely
   contains "403" must not be misread as an attestation 403.
"""
from __future__ import annotations

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock


from custom_components.mycupra_connect.cariad.models import VehicleData

# ── 2. UUID last-resort fallback (openWB vweuda catalogue) ────────────────────

# ── 3. OLA 403: status-keyed, not substring-keyed ─────────────────────────────

# ── 1. Empty-ZIP clobber in the manual-refresh write path ─────────────────────

class TestManualRefreshNoDataKeepsLastGood:
    def _coord(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord._vehicles_lock = threading.Lock()
        coord._was_available = True
        coord._started = True
        coord._cariad_client = MagicMock()
        coord._persist_website_cookies = MagicMock()
        coord._persist_supplementary_cookies = MagicMock()
        coord._persist_companion_rate_limit = MagicMock()
        coord.vehicles = {"VIN1": {"battery_soc": 80, "odometer_km": 12345}}
        return coord

    def test_no_data_refresh_keeps_last_good(self) -> None:
        coord = self._coord()
        # an empty/failed portal ZIP -> a bare no_data VehicleData.
        empty = VehicleData(vin="VIN1", no_data=True)
        coord._cariad_client.get_status = AsyncMock(return_value=empty)
        result = asyncio.run(coord._async_update_data())
        # last-known-good MUST survive — this is the #702 clobber the fix closes.
        assert coord.vehicles["VIN1"]["battery_soc"] == 80
        assert coord.vehicles["VIN1"]["odometer_km"] == 12345
        assert result["VIN1"]["battery_soc"] == 80
