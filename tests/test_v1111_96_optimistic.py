# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Commands show their result at once and revert it when they fail.

Toggling the climate, charging or window heating flips the local state
immediately, so the dashboard feels responsive.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest


# ─────────────────────────────────────────────────────────────────────────────
# 3B-Part-3 Optimistic UI
# ─────────────────────────────────────────────────────────────────────────────


def _make_coord_with_vehicle():
    """Build a coordinator stub with one vehicle and mocked client."""
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
    import threading

    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = MagicMock()
    coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen", "spin": "1234"}
    coord.entry.options = {}
    coord._vehicles_lock = threading.Lock()
    coord.vehicles = {
        "VINX": {
            "doors_locked": False,
            "climatisation_state": "OFF",
            "climatisation_active": False,
            "charging_state": "NOT_CHARGING",
            "is_charging": False,
            "window_heating_front": False,
            "window_heating_back": False,
        }
    }
    coord._cariad_client = MagicMock()
    coord._cariad_client.command_lock = AsyncMock()
    coord._cariad_client.command_unlock = AsyncMock()
    coord._cariad_client.command_start_climate = AsyncMock()
    coord._cariad_client.command_stop_climate = AsyncMock()
    coord._cariad_client.command_start_charging = AsyncMock()
    coord._cariad_client.command_stop_charging = AsyncMock()
    coord._cariad_client.command_start_window_heating = AsyncMock()
    coord._cariad_client.command_stop_window_heating = AsyncMock()
    coord.async_request_refresh = AsyncMock()
    coord.async_set_updated_data = MagicMock()
    return coord


class TestOptimisticClimate:
    def test_start_climate_sets_active_immediately(self):
        coord = _make_coord_with_vehicle()
        asyncio.run(
            coord.async_start_climatisation("VINX")
        )
        assert coord.vehicles["VINX"]["climatisation_active"] is True
        assert coord.vehicles["VINX"]["climatisation_state"] == "VENTILATION"

    def test_stop_climate_sets_off_immediately(self):
        coord = _make_coord_with_vehicle()
        coord.vehicles["VINX"]["climatisation_active"] = True
        coord.vehicles["VINX"]["climatisation_state"] = "HEATING"
        asyncio.run(
            coord.async_stop_climatisation("VINX")
        )
        assert coord.vehicles["VINX"]["climatisation_active"] is False
        assert coord.vehicles["VINX"]["climatisation_state"] == "OFF"


class TestOptimisticCharging:
    def test_start_charging_flips_is_charging(self):
        coord = _make_coord_with_vehicle()
        asyncio.run(
            coord.async_start_charging("VINX")
        )
        assert coord.vehicles["VINX"]["is_charging"] is True
        assert coord.vehicles["VINX"]["charging_state"] == "CHARGING"

    def test_stop_charging_reverts_on_failure(self):
        from homeassistant.exceptions import HomeAssistantError

        from custom_components.mycupra_connect.cariad.exceptions import VehicleCommandError

        coord = _make_coord_with_vehicle()
        coord.vehicles["VINX"]["is_charging"] = True
        coord.vehicles["VINX"]["charging_state"] = "CHARGING"
        coord._cariad_client.command_stop_charging = AsyncMock(
            side_effect=VehicleCommandError("command", "refused"),
        )
        # v2.18.0 (#659) — see the lock test above: the type changed, the
        # revert this test exists for did not.
        with pytest.raises(HomeAssistantError):
            asyncio.run(
                coord.async_stop_charging("VINX")
            )
        # Reverted
        assert coord.vehicles["VINX"]["is_charging"] is True
        assert coord.vehicles["VINX"]["charging_state"] == "CHARGING"


class TestOptimisticWindowHeating:
    def test_start_window_heating_flips_the_state(self):
        coord = _make_coord_with_vehicle()
        asyncio.run(
            coord.async_start_window_heating("VINX")
        )
        assert coord.vehicles["VINX"]["window_heating_front"] is True


class TestOptimisticHelpers:
    """Direct unit tests for the helper methods themselves."""

    def test_optimistic_set_returns_previous_snapshot(self):
        coord = _make_coord_with_vehicle()
        prev = coord._optimistic_set("VINX", {"doors_locked": True})
        assert prev == {"doors_locked": False}
        assert coord.vehicles["VINX"]["doors_locked"] is True

    def test_optimistic_revert_restores_previous(self):
        coord = _make_coord_with_vehicle()
        coord._optimistic_set("VINX", {"doors_locked": True, "is_charging": True})
        coord._optimistic_revert(
            "VINX",
            {"doors_locked": False, "is_charging": False},
        )
        assert coord.vehicles["VINX"]["doors_locked"] is False
        assert coord.vehicles["VINX"]["is_charging"] is False

    def test_optimistic_set_unknown_vin_returns_empty(self):
        """Defensive: if VIN isn't tracked yet, helper returns empty
        snapshot rather than crashing."""
        coord = _make_coord_with_vehicle()
        prev = coord._optimistic_set("UNKNOWN_VIN", {"doors_locked": True})
        assert prev == {}

    def test_optimistic_set_pushes_update_to_ha(self):
        coord = _make_coord_with_vehicle()
        coord._optimistic_set("VINX", {"doors_locked": True})
        # async_set_updated_data was called so HA notifies entity listeners
        assert coord.async_set_updated_data.called
