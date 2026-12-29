# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-VIN per-command-class locks."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .coordinator import VagConnectCoordinator


class CommandDispatcher:
    """Owns the per-VIN per-command-class locks."""

    def __init__(self, coordinator: VagConnectCoordinator) -> None:
        self._coordinator = coordinator
        # v1.13.0 (#63 Phase 2) — per-VIN per-command-class asyncio.Lock
        # so a stuck command doesn't permanently freeze the entity.
        # ``command_class`` is the high-level grouping (e.g. ``"lock"``,
        # ``"climate"``, ``"charging"``) — finer than command_id (which
        # distinguishes start/stop) so the user can still do
        # ``start_climate`` while a previous ``stop_climate`` is in flight.
        self._command_locks: dict[tuple[str, str], asyncio.Lock] = {}

    def get_command_lock(self, vin: str, command_class: str) -> asyncio.Lock:
        """Lazily create a per-VIN per-command-class lock and return it."""
        key = (vin, command_class)
        lock = self._command_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._command_locks[key] = lock
        return lock
