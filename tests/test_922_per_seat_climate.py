# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#922 — persistent per-seat selection for climate pre-conditioning.

The ``start_climate_control`` service already accepts ``seat_fl/fr/rl/rr``, but
the plain climate entity (turn on) and the ``start_climatisation`` service heat
whatever zones the car reports by default. This adds a stored per-seat choice
(four CONFIG switches, kept in ``entry.options``) that the climate start reads,
so turning climate on from the UI or an automation pre-heats exactly the chosen
seats. Audi + VW EU only — other backends drop the zone flags.
"""
from __future__ import annotations

import types
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

VIN = "WAUZZZTESTVHN0001"


def _coord(brand: str = "audi") -> VagConnectCoordinator:
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = types.SimpleNamespace(data={"brand": brand}, options={})

    def _update(entry: object, *, options: dict) -> None:
        entry.options = options  # type: ignore[attr-defined]

    coord.hass = MagicMock()
    coord.hass.config_entries.async_update_entry = _update
    coord._ppe_climate_kwargs = MagicMock(return_value={})  # type: ignore[method-assign]
    coord._cariad_cmd_optimistic = AsyncMock()  # type: ignore[method-assign]
    coord.async_start_climate_control = AsyncMock()  # type: ignore[method-assign]
    return coord


class TestClimateStartRouting:
    @pytest.mark.asyncio
    async def test_no_seats_uses_plain_start(self) -> None:
        coord = _coord()
        await coord.async_start_climatisation(VIN)
        coord.async_start_climate_control.assert_not_awaited()
        coord._cariad_cmd_optimistic.assert_awaited_once()
        assert coord._cariad_cmd_optimistic.await_args.args[:2] == (
            VIN, "command_start_climate",
        )
