# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""b13 — HA-near clean-up: PARALLEL_UPDATES, device-lookup deprecation guard,
and the redacted 401 auth-state debug capture (#1340).
"""
from __future__ import annotations

import importlib

from unittest.mock import MagicMock

import pytest

from custom_components.mycupra_connect.const import DOMAIN


# ── platinum parallel-updates rule is declared at MODULE level on every platform

_PLATFORMS = [
    "binary_sensor", "button", "calendar", "climate", "device_tracker",
    "image", "lock", "number", "select", "sensor", "switch", "time", "update",
]


@pytest.mark.parametrize("platform", _PLATFORMS)
def test_platform_declares_module_level_parallel_updates(platform: str) -> None:
    # HA reads PARALLEL_UPDATES as a MODULE attribute; an entity attr is a no-op.
    # Guards the platinum quality-scale rule being actually in effect.
    mod = importlib.import_module(f"custom_components.mycupra_connect.{platform}")
    assert getattr(mod, "PARALLEL_UPDATES", None) == 0


# ── device lookup uses the non-deprecated entry-scoped API when available ─────

class _Coord:
    """Bind the real coordinator method onto a tiny stub carrying self.entry."""

    def __init__(self) -> None:
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        self._lookup = VagConnectCoordinator._lookup_own_device.__get__(self)
        self.entry = MagicMock()
        self.entry.entry_id = "e1"


def test_lookup_uses_by_identifier_when_present() -> None:
    coord = _Coord()
    registry = MagicMock(spec=["async_get_device_by_identifier"])
    registry.async_get_device_by_identifier.return_value = "DEV"
    out = coord._lookup(registry, "WVWZZZ1KZAM000001")
    # entry-scoped call: single TUPLE identifier + the config entry id
    registry.async_get_device_by_identifier.assert_called_once_with(
        (DOMAIN, "WVWZZZ1KZAM000001"), "e1"
    )
    assert out == "DEV"


def test_lookup_falls_back_on_old_core() -> None:
    coord = _Coord()
    # a pre-2026.8 core has no async_get_device_by_identifier
    registry = MagicMock(spec=["async_get_device"])
    registry.async_get_device.return_value = "OLD"
    out = coord._lookup(registry, "WVWZZZ1KZAM000001")
    registry.async_get_device.assert_called_once_with(
        identifiers={(DOMAIN, "WVWZZZ1KZAM000001")}
    )
    assert out == "OLD"


# ── the 401 auth-state debug capture is safe + redacted ───────────────────────
