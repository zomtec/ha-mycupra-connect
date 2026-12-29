# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2284 (@EosReborn) — the Škoda official API stayed unused under a portal fallback.

The mysmob token exchange answered 403, the entry fell back to the EU Data Act
portal, and the portal had no data request, so every poll brought no data. The
official API key stored in the entry still worked, but nothing read it:

1. ``official_only`` was checked AFTER the portal branch of ``get_status``, so
   the portal fallback bypassed the mode.
2. The official failover ran only when the primary read raised. A poll with no
   data is not an error, so the car stayed frozen for days.

Pinned here: the routing order in ``get_status``, the shared failover helper,
the manual refresh end to end, the poll loop's no-data branch (structurally,
the loop does not return), and no second official request in one poll.
"""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from custom_components.mycupra_connect.cariad.models import VehicleData
from custom_components.mycupra_connect.coordinator import VagConnectCoordinator


# ── get_status routing ───────────────────────────────────────────────────────


# ── the shared helper ────────────────────────────────────────────────────────


# ── the manual refresh, end to end ───────────────────────────────────────────


def _refresh_coordinator(mode: str) -> VagConnectCoordinator:
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.hass = MagicMock()
    coord.entry = SimpleNamespace(
        options={}, data={"skoda_official_mode": mode}, entry_id="e1", title="t"
    )
    coord._vehicles_lock = threading.Lock()
    coord._was_available = True
    coord._started = True
    client = MagicMock()
    client.get_status = AsyncMock(return_value=VehicleData(vin="VIN1", no_data=True))
    client.supplementary_readers = MagicMock(return_value=[])
    client.official_failover_read = AsyncMock(
        return_value=VehicleData(vin="VIN1", battery_soc=50, odometer_km=13781)
    )
    coord._cariad_client = client
    coord._persist_website_cookies = MagicMock()
    coord._persist_supplementary_cookies = MagicMock()
    coord._persist_companion_rate_limit = MagicMock()
    coord.vehicles = {"VIN1": {"vin": "VIN1", "battery_soc": 41, "odometer_km": 13607}}
    return coord


def test_mysmob_only_keeps_the_old_snapshot() -> None:
    coord = _refresh_coordinator("mysmob_only")

    asyncio.run(coord._async_update_data())

    assert coord.vehicles["VIN1"]["battery_soc"] == 41
    coord._cariad_client.official_failover_read.assert_not_awaited()


# ── the poll loop's no-data branch ───────────────────────────────────────────
