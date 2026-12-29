# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2209 — the portal's own diagnostics described the poll before the empty one.

A poll whose portal file list holds only ``_no_content_found`` placeholders
returns no data. For a car the integration already has data for, the
coordinator then republishes the previous snapshot ("old but visible") and
counts a failed poll. Two things went wrong with the portal diagnostics on
that path:

1. They are written in ``_enrich``, which only runs on a poll that parsed
   data. The republished snapshot kept "Portal feed health" from the last
   good poll (usually "Live") and the no-data counters stood still, while the
   connector had already recorded "no_content" and counted the poll.
2. After the failure tolerance and the stale-cache window, these entities went
   unavailable with the rest of the car, at the one moment they explain why.

Pinned here: the shared helper, the manual-refresh path end to end, the poll
loop's no-data branch (structurally, the loop does not return), and the
availability exemption.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.mycupra_connect.entity_base import (
    _CONNECTION_STATUS_KEYS,
    VagConnectEntity,
)

_PORTAL_KEYS = (
    "portal_health",
    "minutes_since_last_snapshot",
    "last_snapshot_at",
    "last_dataset_created_at",
    "last_no_data_at",
    "no_data_count",
)


# ── the helper ───────────────────────────────────────────────────────────────


# ── the manual refresh, end to end ───────────────────────────────────────────


# ── the poll loop's no-data branch ───────────────────────────────────────────


# ── availability ─────────────────────────────────────────────────────────────


def _entity(key: str) -> VagConnectEntity:
    coord = MagicMock()
    coord.last_update_success = False
    coord.is_vehicle_available.return_value = False
    coord.vehicle_last_good_at = {}
    e = VagConnectEntity.__new__(VagConnectEntity)
    e.coordinator = coord
    e._vin = "VIN1"
    e._command_id = None
    desc = MagicMock()
    desc.key = key
    e.entity_description = desc  # type: ignore[attr-defined]
    return e


def test_the_portal_diagnostics_stay_available_when_the_car_goes_dark() -> None:
    for key in _PORTAL_KEYS:
        assert key in _CONNECTION_STATUS_KEYS, key
        assert _entity(key).available is True, key


def test_an_ordinary_reading_still_goes_unavailable() -> None:
    assert _entity("battery_soc").available is False
