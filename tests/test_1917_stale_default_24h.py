# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1917 - "Data stale" switches on after 24 h by default, not 72 h.

Maintainer decision of 2026-12-01. The reporter's Q6 showed values 47 h old with
"Data stale" off. The option ``stale_threshold_hours`` keeps its range (1 to
168) and an explicit value still wins; only the default moves. The stale-data
Repair keeps its own 72 h floor.
"""
from __future__ import annotations

import threading
from unittest.mock import AsyncMock, MagicMock

from custom_components.mycupra_connect.const import DEFAULT_STALE_THRESHOLD_HOURS
from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

OPT = "stale_threshold_hours"


def _coord(options: dict | None = None) -> VagConnectCoordinator:
    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c.hass = MagicMock()
    c.hass.async_add_executor_job = AsyncMock(return_value=None)
    c.entry = MagicMock()
    c.entry.data = {"strategy": "companion_adb", "brand": "volkswagen", "username": "t@t.com", "password": "x", "spin": ""}
    c.entry.options = {"scan_interval": 10, **(options or {})}
    c.entry.entry_id = "entryX"
    c._vehicles_lock = threading.Lock()
    c._cariad_client = MagicMock()
    c._cariad_client._image_data = {}
    c._cariad_client._eu_portal = None
    c._cariad_client._supplementary_eu_portal = None
    c.vehicle_static_info = {}
    c._was_available = True
    c.data = None
    c.vehicles = {}
    return c


def test_the_default_is_24_hours() -> None:
    assert DEFAULT_STALE_THRESHOLD_HOURS == 24
    assert _coord()._stale_threshold_s() == 24 * 3600


def test_an_entry_that_never_set_the_option_gets_the_new_default() -> None:
    c = _coord()
    c.entry.options = {"scan_interval": 10}
    assert OPT not in c.entry.options and OPT not in c.entry.data
    assert c._stale_threshold_s() == 24 * 3600
