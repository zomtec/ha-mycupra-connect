# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only mode (#63): the helper and the platforms that respect it (#543)."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock



# ─────────────────────────────────────────────────────────────────────────────
# #63 — Read-only mode
# ─────────────────────────────────────────────────────────────────────────────


def _coord_with_read_only(read_only: bool):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = MagicMock()
    coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen"}
    coord.entry.options = {"read_only_mode": read_only}
    coord.vehicles = {"VINX": {"has_battery": True, "model": "Test"}}
    coord._cariad_client = MagicMock()
    # v1.25.0 PR-C — platforms now use register_dynamic_spawner which calls
    # coordinator.async_add_listener(). DataUpdateCoordinator initialises
    # ``_listeners`` in ``__init__``; bypassed here via ``__new__``. Stub
    # ``async_add_listener`` so the listener-registration path runs without
    # AttributeError.
    coord.async_add_listener = MagicMock(return_value=lambda: None)
    return coord


class TestReadOnlyMode:
    def test_helper_reads_options_first(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.entry = MagicMock()
        coord.entry.options = {"read_only_mode": True}
        coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen"}
        assert coord.is_read_only() is True

    def test_helper_falls_back_to_data(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.entry = MagicMock()
        coord.entry.options = {}
        coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen", "read_only_mode": True}
        assert coord.is_read_only() is True

    def test_helper_default_false(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.entry = MagicMock()
        coord.entry.options = {}
        coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen"}
        assert coord.is_read_only() is False

    def test_lock_setup_skipped_when_read_only(self):
        from custom_components.mycupra_connect.lock import async_setup_entry as lock_setup

        coord = _coord_with_read_only(True)
        entry = MagicMock()
        entry.runtime_data = coord
        added = []
        asyncio.run(
            lock_setup(MagicMock(), entry, added.append)
        )
        # Lock platform returned early — no entities passed to add
        assert added == []

    def test_climate_setup_skipped_when_read_only(self):
        from custom_components.mycupra_connect.climate import async_setup_entry

        coord = _coord_with_read_only(True)
        entry = MagicMock()
        entry.runtime_data = coord
        added = []
        asyncio.run(
            async_setup_entry(MagicMock(), entry, added.append)
        )
        assert added == []

    def test_number_setup_skipped_when_read_only(self):
        # v2.23.0 (#847) — the COMMAND sliders stay skipped in read-only mode,
        # but the account-scoped poll-interval number is created for EVERY entry
        # (portal / read-only users want to tune polling too).
        from custom_components.mycupra_connect.number import (
            VagConnectScanIntervalNumber,
            async_setup_entry,
        )

        coord = _coord_with_read_only(True)
        entry = MagicMock()
        entry.runtime_data = coord
        added: list = []
        asyncio.run(
            async_setup_entry(MagicMock(), entry, added.extend)
        )
        assert len(added) == 1
        assert isinstance(added[0], VagConnectScanIntervalNumber)

    def test_normal_mode_creates_entities(self):
        """Read-only=False → entities ARE created."""
        from custom_components.mycupra_connect.lock import async_setup_entry as lock_setup

        coord = _coord_with_read_only(False)
        entry = MagicMock()
        entry.runtime_data = coord
        added: list[list] = []
        # async_add_entities is normally called with a list — capture it
        def _capture(things):
            added.append(list(things))
        asyncio.run(
            lock_setup(MagicMock(), entry, _capture)
        )
        assert added and len(added[0]) == 1  # one VagDoorLock for VINX


class TestReadOnlyOptionsPrecedence543:
    """Issue #543 — Options-Flow value must win over initial-config data.

    Initial setup force-sets ``data[read_only]=True`` for some paths; when the
    user later DISABLES read-only via the Options Flow, the old OR kept
    returning True (data won) and commands stayed blocked. The documented
    precedence is options > data > False.
    """

    @staticmethod
    def _coord(options, data):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.entry = MagicMock()
        coord.entry.options = options
        coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen", **data}
        # No portal strategy / MBB channel — exercise the options/data branch.
        coord._cariad_client = None
        return coord

    def test_options_false_overrides_data_true(self):
        """#543 core: data forced True but Options disables → commands allowed."""
        coord = self._coord({"read_only_mode": False}, {"read_only_mode": True})
        assert coord.is_read_only() is False

    def test_options_true_wins(self):
        coord = self._coord({"read_only_mode": True}, {})
        assert coord.is_read_only() is True

    def test_neither_set_defaults_false(self):
        coord = self._coord({}, {})
        assert coord.is_read_only() is False

    def test_data_true_no_options_key_backcompat(self):
        """Options never set the key → data is the fallback (back-compat)."""
        coord = self._coord({}, {"read_only_mode": True})
        assert coord.is_read_only() is True
