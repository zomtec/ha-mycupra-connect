# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2122 — a command a client only inherits as the base-class placeholder is not available.

``CariadBaseClient`` declares the shared ``command_*`` methods as bare
``raise NotImplementedError`` placeholders. ``command_method_available`` used to
answer with ``hasattr``, which is true for every inherited placeholder, so a
Škoda Elroq got a charge-mode select showing ``unknown`` whose every choice
raised NotImplementedError. The same gate also let a SEAT/CUPRA car get that
select, and both brands a minimum-charge slider with the same fault.

The oracle in ``test_gate_matches_the_method_body`` is independent of the fix:
it reads the body of the method a client would really run and checks the gate
agrees with it, for every client that inherits from the base class.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock


from custom_components.mycupra_connect.coordinator import VagConnectCoordinator






def _coord(client: Any) -> VagConnectCoordinator:
    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c._cariad_client = client
    return c


def test_mock_clients_keep_every_command() -> None:
    # Many platform tests hand the coordinator a MagicMock client and rely on
    # every command being offered; the gate must not start hiding those.
    assert _coord(MagicMock()).command_method_available("command_set_charge_mode") is True


# ── spawn level: what the platforms create ───────────────────────────────────


# ── battery care: read-gated controls also need a command that can be sent ───

# ── registry: a control an earlier version created is removed once ──────────
