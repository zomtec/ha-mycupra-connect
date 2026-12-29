# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.14.0 — Audi Feature Pack Bundle.

Four feature groups:

A) #24 Trip Statistics — `_parse_trip_statistics` pure function +
   `VWEUClient.get_trip_statistics` URL/params + coordinator
   `refresh_trip_statistics` brand-restriction + 1h cache.
B) #28 Audi ICE Engine Start — two-step S-PIN flow + endpoint URLs +
   request body shapes + S-PIN-required guard + engine stop endpoint.
C) #29 PPC Climate Body conditional — `command_start_climate(ppe_mode=True)`
   uses the PPE body shape (no targetTemperature, climatisationMode mandatory).
D) Capability-Map Audi-only Engine Start — Audi has command_engine_start,
   VW EU does not.

Plus E) #116 Scout-Pfade — registered EXPECTED_KEYS for skoda
``primaryEngineRange.*`` + ``predictiveMaintenance.setting.*`` wildcard.
"""

from __future__ import annotations




# ─────────────────────────────────────────────────────────────────────────────
# A) #24 — Trip Statistics
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# B) #28 — Audi ICE Engine Start
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# C) #29 — PPC Climate Body conditional
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# D) Capability-Map — Audi-only Engine Start
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# E) #116 Scout-Pfade — Skoda EXPECTED_KEYS extensions
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# F) Coordinator command-class registry — engine grouping
# ─────────────────────────────────────────────────────────────────────────────


class TestEngineCommandClass:
    """Engine start/stop share the same lock class so they serialize."""

    def test_engine_start_and_stop_share_class(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        cmd_class = VagConnectCoordinator._COMMAND_CLASS
        assert cmd_class["command_engine_start"] == "engine"
        assert cmd_class["command_engine_stop"] == "engine"
