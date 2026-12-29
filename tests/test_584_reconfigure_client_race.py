# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#584 — manual refresh must not crash when Reconfigure nulls the client.

Mattheisen87 saw ``'NoneType' object has no attribute 'get_status'`` right after
a Reconfigure. A Reconfigure runs an unload that sets ``self._cariad_client =
None``; ``_async_update_data`` had checked the client for None at the top, then
``await``-ed ``_refresh_mbb_command_capabilities()`` — and the unload landed in
that window, so the following ``self._cariad_client.get_status`` dereferenced
None. The fix captures the client into a local right after the guard and uses
that local, so a mid-flight null can't turn the read into a NoneType crash.
"""

from __future__ import annotations

import asyncio
import threading

from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

VIN = "WVWZZZ3CZ9W000000"


def _coord(client) -> VagConnectCoordinator:
    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c._started = True
    c._cariad_client = client
    c._vehicles_lock = threading.Lock()
    c.vehicles = {VIN: {"cached": True}}
    return c


class TestReconfigureClientRace:

    def test_client_none_at_entry_returns_cached(self) -> None:
        coord = _coord(None)
        result = asyncio.run(coord._async_update_data())
        assert result == {VIN: {"cached": True}}
