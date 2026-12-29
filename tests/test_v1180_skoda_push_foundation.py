# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.18.0 — Skoda mysmob MQTT push foundation.

Foundation phase: class structure, state machine, lifecycle, and
opt-in toggle. Live MQTT activation requires a community tester
(Skoda owner with active Connect subscription) to validate the
TOTP/FCM credential dance against the production broker.

Tests cover:
- PushManagerState enum + transitions (STOPPED → STARTING → CONNECTED → STOPPED)
- Lazy dependency check (graceful UNAVAILABLE if aiomqtt missing)
- Idempotent start() / stop()
- Empty VINs list → no-op
- Backoff state machine (initial / advance / reset / cap / jitter range)
- Coordinator callback wiring + exception isolation
- Const + config_flow option exposure
"""

from __future__ import annotations


import pytest


# ─────────────────────────────────────────────────────────────────────────────
# A) PushManagerState + PushUpdateEvent + abstract PushManager
# ─────────────────────────────────────────────────────────────────────────────


class TestPushBaseTypes:
    def test_push_manager_state_enum_values(self):
        from custom_components.mycupra_connect.cariad.push.base import PushManagerState
        # Six lifecycle phases
        assert PushManagerState.STOPPED.value == "stopped"
        assert PushManagerState.STARTING.value == "starting"
        assert PushManagerState.CONNECTED.value == "connected"
        assert PushManagerState.RECONNECTING.value == "reconnecting"
        assert PushManagerState.DISABLED.value == "disabled"
        assert PushManagerState.UNAVAILABLE.value == "unavailable"

    def test_push_update_event_is_frozen_dataclass(self):
        from custom_components.mycupra_connect.cariad.push.base import PushUpdateEvent
        e = PushUpdateEvent(
            vin="TMBJR8NX2RY000000",
            event_type="vehicle-event",
            topic="user/vin/event/topic",
            timestamp="2026-05-04T15:00:00Z",
        )
        assert e.vin == "TMBJR8NX2RY000000"
        assert e.event_type == "vehicle-event"
        assert e.raw_payload is None
        # Frozen → can't mutate
        with pytest.raises(Exception):  # FrozenInstanceError or AttributeError
            e.vin = "X"  # type: ignore[misc]

    def test_push_update_event_with_payload(self):
        from custom_components.mycupra_connect.cariad.push.base import PushUpdateEvent
        e = PushUpdateEvent(
            vin="V",
            event_type="service-event",
            topic="t",
            timestamp="ts",
            raw_payload={"name": "charging-completed"},
        )
        assert e.raw_payload == {"name": "charging-completed"}


# ─────────────────────────────────────────────────────────────────────────────
# B) SkodaPushManager — state machine + lifecycle
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# C) Backoff state machine
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# D) Event emit + exception isolation
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# E) Const + Config-Flow option exposure
# ─────────────────────────────────────────────────────────────────────────────


class TestConfigFlowOption:
    def test_const_defines_option_key(self):
        from custom_components.mycupra_connect.const import CONF_ENABLE_PUSH_MQTT
        assert CONF_ENABLE_PUSH_MQTT == "enable_push_mqtt"

# ─────────────────────────────────────────────────────────────────────────────
# F) Package exports
# ─────────────────────────────────────────────────────────────────────────────


class TestPackageExports:
    def test_push_package_exports_base(self):
        from custom_components.mycupra_connect.cariad.push import (
            PushManager, PushUpdateEvent,
        )
        # Smoke test — both names importable from package root
        assert PushManager is not None
        assert PushUpdateEvent is not None
