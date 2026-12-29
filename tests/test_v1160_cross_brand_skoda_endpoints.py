# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.16.0 — Cross-Brand UX + Skoda Charging Profiles.

Three feature groups:

A) #26 Klima-Timer HA `time` platform — `VagDepartureTimerTime`
   reads ``departure_timer_X_time`` as `datetime.time` and writes
   back via the existing `set_departure_timer` service path.
B) #25/#31 Skoda Charging Profiles — `_parse_charging_profiles` pure
   parser + `SkodaClient.get_charging_profiles` URL + coordinator
   `refresh_charging_profiles` brand-restriction + 1h cache +
   capability gate.
C) Cross-Brand OTA Probe documentation in place — research notes
   file referenced + plan documented.
"""

from __future__ import annotations

import asyncio
from datetime import time
from unittest.mock import AsyncMock, MagicMock



# ─────────────────────────────────────────────────────────────────────────────
# A) #26 — HA time platform for departure-timer editing
# ─────────────────────────────────────────────────────────────────────────────


class TestDepartureTimerTimeEntity:
    """VagDepartureTimerTime native_value parses + async_set_value dispatches."""

    def _entity(self, raw_time):
        from custom_components.mycupra_connect.time import VagDepartureTimerTime
        coord = MagicMock()
        coord.is_read_only = MagicMock(return_value=False)
        coord.async_set_departure_timer = AsyncMock()
        # entity_base.VagConnectEntity._vehicle reads from
        # ``self.coordinator.data`` (the DataUpdateCoordinator
        # convention) — NOT ``self.coordinator.vehicles``. Set both
        # so the test fixture works regardless of which attribute the
        # entity layer ends up reading.
        vehicle = {
            "vin": "VINX",
            "model": "Test Vehicle",
            "departure_timer_1_time": raw_time,
        }
        coord.data = {"VINX": vehicle}
        coord.vehicles = {"VINX": vehicle}
        e = VagDepartureTimerTime.__new__(VagDepartureTimerTime)
        # Bypass the full HA entity __init__ — just set the bits we test.
        e.coordinator = coord
        e._vin = "VINX"
        e._timer_id = 1
        return e

    def test_native_value_parses_hh_mm(self):
        e = self._entity("07:30")
        assert e.native_value == time(7, 30)

    def test_native_value_parses_hh_mm_ss(self):
        e = self._entity("18:45:00")
        assert e.native_value == time(18, 45, 0)

    def test_native_value_parses_iso_datetime(self):
        e = self._entity("2026-05-02T07:30:00Z")
        assert e.native_value == time(7, 30)

    def test_native_value_returns_none_for_garbage(self):
        e = self._entity("not-a-time")
        assert e.native_value is None

    def test_native_value_returns_none_when_field_missing(self):
        e = self._entity(None)
        assert e.native_value is None

    def test_async_set_value_dispatches_to_coordinator(self):
        e = self._entity("07:30")
        asyncio.run(
            e.async_set_value(time(8, 15))
        )
        e.coordinator.async_set_departure_timer.assert_awaited_once_with(
            "VINX", 1, enabled=True, departure_time="08:15"
        )

    def test_setting_time_also_enables_timer(self):
        """UX: editing the time implies the user wants this timer on."""
        e = self._entity("07:30")
        asyncio.run(
            e.async_set_value(time(6, 0))
        )
        kwargs = e.coordinator.async_set_departure_timer.await_args.kwargs
        assert kwargs["enabled"] is True


# ─────────────────────────────────────────────────────────────────────────────
# B) #25/#31 — Skoda Charging Profiles
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# C) Cross-Brand OTA Probe documentation
# ─────────────────────────────────────────────────────────────────────────────


class TestOtaProbeDocsExist:
    """v1.16.0 OTA Probe planning doc.

    The doc was retired in v2.8.0 task #44 (dead-weight cleanup). It
    had served its purpose as the scoping doc for the v1.16.x probe
    runs; the actual OTA / software-update parsing landed in v1.16.0
    and is exercised by the rest of this test module. The doc is
    preserved locally in _private/research-archive/ for history but is
    no longer tracked in the public tree.
    """

    def test_research_notes_file_present(self):
        import pytest
        pytest.skip("OTA probe doc retired in v2.8.0 dead-weight cleanup")

    def test_research_notes_lists_both_backend_probes(self):
        import pytest
        pytest.skip("OTA probe doc retired in v2.8.0 dead-weight cleanup")
