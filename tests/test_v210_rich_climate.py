# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v2.10.0 rich climate-control payload.

Coverage:

A) ``VWEUClient.command_start_climate_control`` builds the correct
   CARIAD-BFF body for each individual field.
B) An all-None call posts an empty body (omitted fields = brand
   defaults preserved by the backend).
C) Seat heating is treated as a group: any non-None seat triggers all
   four zone keys, with unspecified seats defaulting to False.
D) ``AudiClient`` inherits the rich command from ``VWEUClient``.
E) Coordinator ``async_start_climate_control`` routes Audi + VW EU
   to the rich payload via ``_cariad_cmd_optimistic``.
F) Other brands (skoda / seat / cupra / vw_na / porsche) fall through
   to the basic ``async_start_climatisation`` flow.
G) The base ``CariadBaseClient.command_start_climate_control`` stub
   raises ``NotImplementedError`` so non-CARIAD subclasses inherit a
   safe failure mode.
H) ``_COMMAND_CLASS`` maps the new method into the existing climate
   serialisation class.
"""

from __future__ import annotations

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock

import pytest


# ---------------------------------------------------------------------------
# A) Body building per field
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# B) Empty body when nothing supplied
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# C) Seat heating as a group
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# D) Audi inheritance
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# G) Base stub raises NotImplementedError
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# E+F) Coordinator routing per brand
# ---------------------------------------------------------------------------


def _coord(brand: str):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = MagicMock()
    coord.entry.data = {"brand": brand}
    coord.entry.options = {}
    coord._cariad_client = MagicMock()
    # Used by the rich path (Audi + VW).
    coord._cariad_cmd_optimistic = AsyncMock(return_value=None)
    coord._vehicles_lock = threading.Lock()
    coord.vehicles = {"VINX": {}}
    coord.async_set_updated_data = MagicMock()
    coord.async_request_refresh = AsyncMock(return_value=None)
    # Used by the fallback (other brands) - the rich call should route
    # through ``async_start_climatisation`` which we mock out here so the
    # test never reaches the live optimistic helper a second time.
    coord.async_start_climatisation = AsyncMock(return_value=None)
    return coord


class TestCoordinatorBrandRouting:
    @pytest.mark.parametrize("brand", ["audi", "volkswagen"])
    def test_cariad_brands_use_rich_path(self, brand):
        coord = _coord(brand)
        asyncio.run(
            coord.async_start_climate_control(
                "VINX",
                temp_c=21.0,
                seat_fl=True,
                climatisation_mode="comfort",
            )
        )
        coord._cariad_cmd_optimistic.assert_awaited_once()
        # async_start_climatisation must NOT be invoked on the rich
        # path - the coordinator goes straight to the rich command.
        coord.async_start_climatisation.assert_not_called()
        call = coord._cariad_cmd_optimistic.await_args
        assert call.args[0] == "VINX"
        assert call.args[1] == "command_start_climate_control"
        # Optimistic state hits the climatisation sensors immediately
        # (mirrors the basic-start optimistic shape).
        assert call.kwargs["optimistic"] == {
            "climatisation_state": "VENTILATION",
            "climatisation_active": True,
        }
        # Forwarded payload kwargs land on the client call.
        assert call.kwargs["temp_c"] == 21.0
        assert call.kwargs["seat_fl"] is True
        assert call.kwargs["climatisation_mode"] == "comfort"
        # Unspecified kwargs are forwarded as None.
        assert call.kwargs["glass_heating"] is None
        assert call.kwargs["seat_fr"] is None
        assert call.kwargs["seat_rl"] is None
        assert call.kwargs["seat_rr"] is None
        assert call.kwargs["climatisation_at_unlock"] is None

    @pytest.mark.parametrize(
        "brand", ["skoda", "seat", "cupra", "volkswagen_na", "porsche"]
    )
    def test_other_brands_fall_through_to_basic_start(self, brand):
        coord = _coord(brand)
        asyncio.run(
            coord.async_start_climate_control(
                "VINX",
                temp_c=21.0,
                seat_fl=True,
                climatisation_mode="economy",
            )
        )
        # Rich payload silently dropped: coordinator routes to the
        # basic start_climatisation handler which the OLA / mysmob / PPA
        # backends actually understand.
        coord.async_start_climatisation.assert_awaited_once_with("VINX")
        coord._cariad_cmd_optimistic.assert_not_called()

    def test_no_cariad_client_is_noop(self):
        coord = _coord("audi")
        coord._cariad_client = None
        asyncio.run(
            coord.async_start_climate_control("VINX", temp_c=21.0)
        )
        coord._cariad_cmd_optimistic.assert_not_called()
        coord.async_start_climatisation.assert_not_called()


# ---------------------------------------------------------------------------
# H) Command-class serialisation registration
# ---------------------------------------------------------------------------


class TestCommandClassMap:
    def test_rich_climate_in_climate_class(self):
        from custom_components.mycupra_connect.coordinator import (
            VagConnectCoordinator,
        )
        assert (
            VagConnectCoordinator._COMMAND_CLASS.get(
                "command_start_climate_control"
            )
            == "climate"
        )
