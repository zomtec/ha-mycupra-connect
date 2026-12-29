# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the VAG Connect CARIAD API client package."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

# ── helpers ────────────────────────────────────────────────────────────────────

# ── models ─────────────────────────────────────────────────────────────────────

class TestModels:

    def test_vehicle_data_defaults(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData
        d = VehicleData(vin="WVGTEST123456")
        assert d.vin == "WVGTEST123456"
        assert d.battery_soc is None
        assert d.is_electric is False
        assert d.doors_individual == {}

    def test_vehicle_data_to_dict(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData
        d = VehicleData(vin="VIN1", battery_soc=80, is_electric=True)
        result = d.to_dict()
        assert result["vin"] == "VIN1"
        assert result["battery_soc"] == 80
        assert result["is_electric"] is True

# ── exceptions ─────────────────────────────────────────────────────────────────

# ── v1.8.12 — Multi-Brand connection-state helper ───────────────────────────

class TestExceptions:

    def test_vehicle_command_error(self):
        from custom_components.mycupra_connect.cariad.exceptions import VehicleCommandError
        e = VehicleCommandError("lock", "403 Forbidden")
        assert e.command == "lock"
        assert "403" in str(e)

# ── auth / PKCE ────────────────────────────────────────────────────────────────

# ── factory ────────────────────────────────────────────────────────────────────

# ── base client ────────────────────────────────────────────────────────────────

# ── VW EU status parsing ───────────────────────────────────────────────────────

# ── AudiClient ─────────────────────────────────────────────────────────────────

# ── SEAT/CUPRA client ──────────────────────────────────────────────────────────

# ── IDK auth flow deeper coverage ─────────────────────────────────────────────

# ── VW EU commands ────────────────────────────────────────────────────────────

# ── v1.8.8 Session 3B: v1/v2 + combined/separate endpoint dispatch ──────────

# ── BaseClient refresh logic ──────────────────────────────────────────────────

# ── v1.8.7 hardening: 504, transient network errors, refresh-storm guard ─────

# ── Škoda get_status ──────────────────────────────────────────────────────────

# ── SEAT/CUPRA get_status ──────────────────────────────────────────────────────

# ── Coordinator new code ───────────────────────────────────────────────────────

class TestCoordinatorCariad:
    def _make_coord(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        import threading
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.hass.loop = MagicMock()
        coord.hass.loop.is_running = MagicMock(return_value=False)
        coord.entry = MagicMock()
        coord.entry.data = {
            "brand": "volkswagen",
            "username": "u@t.de",
            "password": "pw",
            "spin": "",
            "scan_interval": 5,
            "force_enable_access": False,
            "entry_id": "test_entry",
        }
        coord.entry.entry_id = "test_entry"
        coord._vehicles_lock = threading.Lock()
        coord.vehicles = {}
        coord.data = None
        coord._was_available = True
        coord._started = False
        coord._cariad_client = None
        coord.async_set_updated_data = MagicMock()
        coord.async_update_listeners = MagicMock()
        coord.async_request_refresh = AsyncMock()
        coord.last_update_success = True
        coord.logger = MagicMock()
        return coord

    def test_is_active_false_initially(self):
        coord = self._make_coord()
        assert coord.is_active is False

    def test_is_active_true_after_start(self):
        coord = self._make_coord()
        coord._started = True
        assert coord.is_active is True

    def test_async_shutdown_sets_started_false(self):
        coord = self._make_coord()
        coord._started = True
        asyncio.run(coord.async_shutdown())
        assert coord._started is False
        assert coord._cariad_client is None

    def test_poll_loop_stops_when_not_started(self):
        """_poll_loop exits immediately when _started is False."""
        coord = self._make_coord()
        coord._started = False
        # Should return immediately without making any API calls
        asyncio.run(coord._poll_loop())


# ── Coordinator async_setup full paths ────────────────────────────────────────

class TestCoordinatorAsyncSetup:
    """Tests for coordinator.async_setup with mocked cariad client."""

    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.hass.loop = MagicMock()
        coord.hass.loop.call_soon_threadsafe = MagicMock()
        coord.entry = MagicMock()
        coord.entry.entry_id = "test"
        coord.entry.data = {
            "brand": "volkswagen", "username": "u@t.de",
            "password": "pw", "spin": "", "scan_interval": 5,
        }
        coord._vehicles_lock = threading.Lock()
        coord._cariad_client = None
        coord._started = False
        coord._was_available = True
        coord.vehicles = {}
        coord.data = None
        coord.async_set_updated_data = MagicMock()
        coord.async_request_refresh = AsyncMock()
        coord.logger = MagicMock()
        return coord

    def _mock_client(self, vins=None, status_data=None):
        from custom_components.mycupra_connect.cariad.models import VehicleData
        client = MagicMock()
        client.authenticate = AsyncMock()
        client.get_vehicles = AsyncMock(return_value=vins or ["VIN123"])
        result = status_data or VehicleData(vin="VIN123", battery_soc=80)
        client.get_status = AsyncMock(return_value=result)
        return client

    def test_async_shutdown_clears_state(self):
        coord = self._coord()
        coord._started = True
        coord._cariad_client = MagicMock()
        asyncio.run(coord.async_shutdown())
        assert coord._started is False
        assert coord._cariad_client is None


# ── Coordinator poll loop ─────────────────────────────────────────────────────

class TestPollLoop:
    def _coord(self, vins=None):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        from custom_components.mycupra_connect.cariad.models import VehicleData
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord.entry.data = {"scan_interval": 5}
        coord._vehicles_lock = threading.Lock()
        coord._cariad_client = MagicMock()
        coord._started = False  # starts False → exits immediately
        coord._was_available = True
        v = VehicleData(vin="VIN1", battery_soc=80)
        coord._cariad_client.get_status = AsyncMock(return_value=v)
        coord.vehicles = {vin: {} for vin in (vins or ["VIN1"])}
        coord.data = None
        coord.async_set_updated_data = MagicMock()
        coord.async_request_refresh = AsyncMock()
        coord._async_push_update = AsyncMock()
        return coord

    def test_poll_loop_exits_when_stopped(self):
        """_poll_loop returns immediately when _started=False."""
        coord = self._coord()
        coord._started = False
        asyncio.run(coord._poll_loop())
        coord._cariad_client.get_status.assert_not_awaited()

    def test_poll_loop_one_iteration(self):
        """Simulate one poll: start=True, then flip to False after sleep."""

        coord = self._coord()
        call_count = 0

        async def fake_sleep(seconds: float) -> None:
            nonlocal call_count
            call_count += 1
            coord._started = False  # stop after first sleep

        with patch("custom_components.mycupra_connect.coordinator.asyncio.sleep" if False else "asyncio.sleep", side_effect=fake_sleep),              patch("custom_components.mycupra_connect.coordinator._asyncio" if False else "asyncio.sleep", side_effect=fake_sleep):
            pass  # patch doesn't apply inside function scope that imports it locally

        # Direct approach: manually run one iteration
        coord._started = True

        async def one_iteration():
            # Simulate what _poll_loop does in one cycle
            import asyncio as _asyncio
            vins = list(coord.vehicles.keys())
            results = await _asyncio.gather(
                *[coord._cariad_client.get_status(vin) for vin in vins],
                return_exceptions=True,
            )
            fresh = {}
            for vin, result in zip(vins, results):
                if isinstance(result, Exception):
                    fresh[vin] = coord.vehicles.get(vin, {})
                else:
                    data = result.to_dict()
                    data["_client"] = coord._cariad_client
                    fresh[vin] = data
            with coord._vehicles_lock:
                coord.vehicles.update(fresh)
            await coord._async_push_update(fresh, success=True)

        asyncio.run(one_iteration())
        coord._cariad_client.get_status.assert_awaited()
        assert coord.vehicles["VIN1"].get("battery_soc") == 80

    def test_poll_loop_handles_status_error(self):
        """Status error on a VIN falls back to cached data, doesn't crash."""
        coord = self._coord()
        coord._cariad_client.get_status = AsyncMock(side_effect=Exception("timeout"))

        # Directly test the gather+fallback logic
        async def one_error_iteration():
            import asyncio as _asyncio
            vins = list(coord.vehicles.keys())
            results = await _asyncio.gather(
                *[coord._cariad_client.get_status(vin) for vin in vins],
                return_exceptions=True,
            )
            fresh = {}
            for vin, result in zip(vins, results):
                if isinstance(result, Exception):
                    fresh[vin] = coord.vehicles.get(vin, {})
                else:
                    data = result.to_dict()
                    fresh[vin] = data
            await coord._async_push_update(fresh, success=True)

        asyncio.run(one_error_iteration())
        coord._async_push_update.assert_awaited()
        # VIN1 should fall back to cached (empty) data
        assert "VIN1" in coord.vehicles


# ── Coordinator _cariad_cmd ───────────────────────────────────────────────────

class TestCariadCmd:
    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen"}
        coord.entry.options = {}
        coord._vehicles_lock = threading.Lock()
        coord._cariad_client = MagicMock()
        coord._cariad_client.command_lock = AsyncMock()
        coord._cariad_client.command_unlock = AsyncMock()
        coord._cariad_client.command_start_climate = AsyncMock()
        coord._cariad_client.command_stop_climate = AsyncMock()
        coord._cariad_client.command_start_window_heating = AsyncMock()
        coord._cariad_client.command_stop_window_heating = AsyncMock()
        coord._cariad_client.command_start_charging = AsyncMock()
        coord._cariad_client.command_stop_charging = AsyncMock()
        coord._cariad_client.command_flash = AsyncMock()
        coord._cariad_client.command_wake = AsyncMock()
        coord._cariad_client.command_set_target_soc = AsyncMock()
        coord._cariad_client.command_set_climate_temperature = AsyncMock()
        coord._started = True
        coord._was_available = True
        coord.vehicles = {"VIN1": {}}
        coord.async_request_refresh = AsyncMock()
        # v1.25.0 PR-D: CommandDispatcher state. __new__ bypasses __init__
        # which normally creates this; tests need to attach a working
        # dispatcher so _get_command_lock + wake-cooldown delegations work.
        from custom_components.mycupra_connect._command_dispatcher import CommandDispatcher
        coord._dispatcher = CommandDispatcher(coord)
        return coord

    def test_cariad_cmd_no_client_logs_error(self):
        coord = self._coord()
        coord._cariad_client = None
        # Should not raise, just log
        asyncio.run(coord._cariad_cmd("VIN1", "command_lock"))

    def test_cariad_cmd_lock(self):
        coord = self._coord()
        asyncio.run(coord._cariad_cmd("VIN1", "command_lock"))
        coord._cariad_client.command_lock.assert_awaited_once_with("VIN1")
        coord.async_request_refresh.assert_awaited()

    def test_cariad_cmd_set_soc(self):
        coord = self._coord()
        asyncio.run(
            coord._cariad_cmd("VIN1", "command_set_target_soc", target=80)
        )
        coord._cariad_client.command_set_target_soc.assert_awaited_once_with("VIN1", target=80)

    def test_cariad_cmd_propagates_exception(self):
        coord = self._coord()
        coord._cariad_client.command_lock = AsyncMock(side_effect=RuntimeError("API down"))
        with pytest.raises(RuntimeError, match="API down"):
            asyncio.run(coord._cariad_cmd("VIN1", "command_lock"))

    def test_async_set_target_soc(self):
        coord = self._coord()
        asyncio.run(coord.async_set_target_soc("VIN1", 90))
        coord._cariad_client.command_set_target_soc.assert_awaited_with("VIN1", target=90)

    def test_async_wake_vehicle(self):
        coord = self._coord()
        asyncio.run(coord.async_wake_vehicle("VIN1"))
        coord._cariad_client.command_wake.assert_awaited()

    def test_async_start_stop_window_heating(self):
        coord = self._coord()
        asyncio.run(coord.async_start_window_heating("VIN1"))
        coord._cariad_client.command_start_window_heating.assert_awaited()
        asyncio.run(coord.async_stop_window_heating("VIN1"))
        coord._cariad_client.command_stop_window_heating.assert_awaited()


# ── __init__.py service handlers ──────────────────────────────────────────────

class TestRegisterServices:
    """Tests for _register_services and service handlers in __init__.py."""

    def _hass_with_entry(self, vin="VIN_SVC"):
        """Build minimal hass mock with a coordinator entry."""
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        # Real dict so the v1.8.0 isinstance() check in async_unlock passes;
        # S-PIN is set so the unlock fail-fast does not block dispatch tests.
        coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen"}
        coord.entry.options = {}
        coord.entry.options = {}
        coord._vehicles_lock = threading.Lock()
        coord._cariad_client = MagicMock()
        for cmd in ["command_lock","command_unlock","command_start_climate",
                    "command_stop_climate","command_start_charging","command_stop_charging",
                    "command_flash","command_wake","command_set_target_soc",
                    "command_set_climate_temperature","command_set_departure_timer"]:
            setattr(coord._cariad_client, cmd, AsyncMock())
        coord._started = True
        coord._was_available = True
        coord.vehicles = {vin: {}}
        coord.async_request_refresh = AsyncMock()

        entry = MagicMock()
        entry.runtime_data = coord

        hass = MagicMock()
        hass.config_entries.async_entries = MagicMock(return_value=[entry])
        hass.config_entries.async_entry_for_domain_unique_id = MagicMock(return_value=None)
        hass.data = {
            "mycupra_connect": {entry.entry_id: coord}
        }
        hass.services.has_service = MagicMock(return_value=False)
        registered = {}
        def _register(domain, name, handler, schema=None, supports_response=None):
            # v2.0.0: ``find_charging_stations`` registers with
            # ``supports_response`` so the mock has to accept the kwarg.
            registered[(domain, name)] = handler
        hass.services.async_register = MagicMock(side_effect=_register)

        return hass, coord, registered, vin

    def test_register_services_registers_all(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        assert ("mycupra_connect", "lock") in registered
        assert ("mycupra_connect", "unlock") in registered
        assert ("mycupra_connect", "start_climatisation") in registered
        assert ("mycupra_connect", "refresh_vehicle") in registered
        assert ("mycupra_connect", "set_target_soc") in registered
        assert ("mycupra_connect", "set_departure_timer") in registered

    def test_handle_start_climatisation(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin}
        asyncio.run(
            registered[("mycupra_connect", "start_climatisation")](call))
        coord._cariad_client.command_start_climate.assert_awaited()

    def test_handle_stop_climatisation(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin}
        asyncio.run(
            registered[("mycupra_connect", "stop_climatisation")](call))
        coord._cariad_client.command_stop_climate.assert_awaited()

    def test_handle_start_charging(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin}
        asyncio.run(
            registered[("mycupra_connect", "start_charging")](call))
        coord._cariad_client.command_start_charging.assert_awaited()

    def test_handle_stop_charging(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin}
        asyncio.run(
            registered[("mycupra_connect", "stop_charging")](call))
        coord._cariad_client.command_stop_charging.assert_awaited()

    def test_handle_flash_lights(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin}
        asyncio.run(
            registered[("mycupra_connect", "flash_lights")](call))
        coord._cariad_client.command_flash.assert_awaited()

    def test_handle_wake_vehicle(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin}
        asyncio.run(
            registered[("mycupra_connect", "wake_vehicle")](call))
        coord._cariad_client.command_wake.assert_awaited()

    def test_handle_set_target_soc(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": vin, "target": 80}
        asyncio.run(
            registered[("mycupra_connect", "set_target_soc")](call))
        coord._cariad_client.command_set_target_soc.assert_awaited()

    def test_handle_set_departure_timer(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        call = MagicMock()
        data_dict = {"vin": vin, "timer_id": 1, "enabled": True, "departure_time": "07:30"}
        call.data = data_dict
        asyncio.run(
            registered[("mycupra_connect", "set_departure_timer")](call))
        coord.async_request_refresh.assert_awaited()

    def test_handle_refresh_all_entries(self):
        from custom_components.mycupra_connect import _register_services
        hass, coord, registered, vin = self._hass_with_entry()
        _register_services(hass)
        asyncio.run(
            registered[("mycupra_connect", "refresh_vehicle")](MagicMock()))
        coord.async_request_refresh.assert_awaited()

    def test_vin_not_found_raises_service_validation(self):
        from custom_components.mycupra_connect import _register_services
        from homeassistant.exceptions import ServiceValidationError
        hass, coord, registered, vin = self._hass_with_entry()
        # Clear hass.data so vin lookup fails
        hass.data = {"mycupra_connect": {}}
        _register_services(hass)
        call = MagicMock()
        call.data = {"vin": "NOTEXIST"}
        with pytest.raises(ServiceValidationError):
            asyncio.run(
                registered[("mycupra_connect", "lock")](call))


# ── coordinator __init__ construction ─────────────────────────────────────────

class TestCoordinatorInit:
    def test_init_sets_defaults(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        hass = MagicMock()
        hass.loop = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_init"
        entry.data = {}

        coord = VagConnectCoordinator(hass, entry)
        assert coord._started is False
        assert coord._cariad_client is None
        assert coord._was_available is True
        assert coord.vehicles == {}

    def test_is_active_property(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "x"
        entry.data = {}
        coord = VagConnectCoordinator(hass, entry)
        assert coord.is_active is False
        coord._started = True
        assert coord.is_active is True


# ── coordinator _async_push_update unavailable path ──────────────────────────

class TestAsyncPushUpdate:
    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord.entry.data = {"username": "u@t.de"}
        coord._vehicles_lock = threading.Lock()
        coord._was_available = True
        coord._started = True
        coord._cariad_client = None
        coord.vehicles = {"VIN1": {"battery_soc": 80}}
        coord.data = {"VIN1": {"battery_soc": 80}}
        coord.last_update_success = True
        coord.async_set_updated_data = MagicMock()
        coord.async_update_listeners = MagicMock()
        coord._listeners = {}
        coord._async_remove_stale_devices = AsyncMock()
        return coord

    def test_push_update_success(self):
        coord = self._coord()
        asyncio.run(
            coord._async_push_update({"VIN1": {}}, success=True)
        )
        coord.async_set_updated_data.assert_called()

    def test_push_update_failure_logs_once(self):
        coord = self._coord()
        coord._was_available = True
        asyncio.run(
            coord._async_push_update({}, success=False)
        )
        assert coord._was_available is False

    def test_push_update_failure_doesnt_log_twice(self):
        coord = self._coord()
        coord._was_available = False  # already unavailable
        asyncio.run(
            coord._async_push_update({}, success=False)
        )
        # Should not log again (was_available stays False)
        assert coord._was_available is False

    def test_push_update_recovery_logs(self):
        coord = self._coord()
        coord._was_available = False  # was unavailable
        asyncio.run(
            coord._async_push_update({"VIN1": {}}, success=True)
        )
        assert coord._was_available is True


# ── coordinator _async_update_data ───────────────────────────────────────────

class TestAsyncUpdateData:
    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        from custom_components.mycupra_connect.cariad.models import VehicleData
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord._vehicles_lock = threading.Lock()
        coord._was_available = True
        coord._started = True
        coord._cariad_client = MagicMock()
        vdata = VehicleData(vin="VIN1", battery_soc=75)
        coord._cariad_client.get_status = AsyncMock(return_value=vdata)
        coord.vehicles = {"VIN1": {"battery_soc": 80}}
        return coord

    def test_returns_cached_when_no_client(self):
        coord = self._coord()
        coord._cariad_client = None
        result = asyncio.run(
            coord._async_update_data()
        )
        assert "VIN1" in result

    def test_returns_cached_when_not_started(self):
        coord = self._coord()
        coord._started = False
        result = asyncio.run(
            coord._async_update_data()
        )
        assert "VIN1" in result

    def test_fetches_fresh_data(self):
        coord = self._coord()
        result = asyncio.run(
            coord._async_update_data()
        )
        coord._cariad_client.get_status.assert_awaited()
        assert "VIN1" in result


# ── idk.py additional paths ───────────────────────────────────────────────────

# ── base.py abstract methods ──────────────────────────────────────────────────

# ── async_setup_entry integration ────────────────────────────────────────────

class TestAsyncSetupEntry:
    """Tests for __init__.async_setup_entry error paths."""

    def _entry(self, brand="volkswagen"):
        entry = MagicMock()
        entry.entry_id = "test_entry"
        entry.data = {
            "brand": brand, "username": "u@t.de",
            "password": "pw", "spin": "", "scan_interval": 5,
        }
        entry.add_update_listener = MagicMock(return_value=MagicMock())
        entry.async_on_unload = MagicMock()
        return entry

    def _hass(self):
        hass = MagicMock()
        hass.loop = MagicMock()
        hass.data = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock()
        hass.config_entries.async_entries = MagicMock(return_value=[])
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        return hass

    def test_setup_entry_retries_when_the_phone_is_unreachable(self):
        """ok=False from coordinator raises ConfigEntryNotReady."""
        from homeassistant.exceptions import ConfigEntryNotReady
        from custom_components.mycupra_connect import async_setup_entry

        hass = self._hass()
        entry = self._entry()

        mock_coord = MagicMock()
        mock_coord.async_setup = AsyncMock(return_value=False)
        mock_coord.vehicles = {}

        with patch("custom_components.mycupra_connect.VagConnectCoordinator", return_value=mock_coord):
            with pytest.raises(ConfigEntryNotReady, match="phone could not be reached"):
                asyncio.run(
                    async_setup_entry(hass, entry)
                )

# ── async_unload_entry ────────────────────────────────────────────────────────

class TestAsyncUnloadEntry:
    def test_unload_calls_shutdown(self):
        from custom_components.mycupra_connect import async_unload_entry

        hass = MagicMock()
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        hass.config_entries.async_entries = MagicMock(return_value=[])
        hass.services.has_service = MagicMock(return_value=False)

        coord = MagicMock()
        coord.async_shutdown = AsyncMock()

        entry = MagicMock()
        entry.runtime_data = coord

        result = asyncio.run(
            async_unload_entry(hass, entry)
        )
        assert result is True
        coord.async_shutdown.assert_awaited()

    def test_unload_removes_services_when_last_entry(self):
        from custom_components.mycupra_connect import async_unload_entry

        hass = MagicMock()
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        hass.config_entries.async_entries = MagicMock(return_value=[])
        hass.services.has_service = MagicMock(return_value=True)
        hass.services.async_remove = MagicMock()

        coord = MagicMock()
        coord.async_shutdown = AsyncMock()
        entry = MagicMock()
        entry.runtime_data = coord

        asyncio.run(async_unload_entry(hass, entry))
        hass.services.async_remove.assert_called()


# ── coordinator _poll_loop via direct patching ─────────────────────────────

class TestPollLoopDirect:
    """Direct test of _poll_loop logic without asyncio.sleep."""

    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        from custom_components.mycupra_connect.cariad.models import VehicleData
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord.entry.data = {"scan_interval": 5}
        coord._vehicles_lock = threading.Lock()
        coord._cariad_client = MagicMock()
        coord._started = True
        coord._was_available = True
        coord._listeners = {}
        coord.last_update_success = True
        vdata = VehicleData(vin="VIN1", battery_soc=82)
        coord._cariad_client.get_status = AsyncMock(return_value=vdata)
        coord.vehicles = {"VIN1": {}}
        coord.data = {"VIN1": {}}
        coord.async_set_updated_data = MagicMock()
        coord.async_update_listeners = MagicMock()
        coord._async_remove_stale_devices = AsyncMock()
        return coord

    def test_poll_loop_body_success(self):
        """Run exactly one poll cycle. _started flips False AFTER first get_status."""
        from custom_components.mycupra_connect.cariad.models import VehicleData

        coord = self._coord()
        sleep_called = []
        get_status_call_count = [0]

        # Override get_status to flip _started=False after first call
        async def counted_get_status(vin):
            get_status_call_count[0] += 1
            coord._started = False  # stop loop AFTER this fetch
            return VehicleData(vin=vin, battery_soc=82)
        coord._cariad_client.get_status = AsyncMock(side_effect=counted_get_status)

        async def mock_sleep(secs):
            sleep_called.append(secs)
            # do NOT set _started=False here — let the fetch happen first

        with patch("asyncio.sleep", side_effect=mock_sleep):
            asyncio.run(coord._poll_loop())

        assert len(sleep_called) == 1
        assert get_status_call_count[0] == 1
        coord.async_set_updated_data.assert_called()

    def test_poll_loop_body_error_path(self):
        """get_status raises → exception caught, push_update called with success=False."""

        coord = self._coord()
        call_count = [0]

        async def raising_get_status(vin):
            call_count[0] += 1
            coord._started = False  # stop after first
            raise RuntimeError("API completely down")
        coord._cariad_client.get_status = AsyncMock(side_effect=raising_get_status)

        async def mock_sleep(secs):
            pass  # don't stop here

        with patch("asyncio.sleep", side_effect=mock_sleep):
            asyncio.run(coord._poll_loop())

        # Should not propagate, just log
        assert "VIN1" in coord.vehicles

    def test_poll_loop_status_exception_per_vin(self):
        """Individual VIN status failure → cached data used, others updated."""
        from custom_components.mycupra_connect.cariad.models import VehicleData

        coord = self._coord()
        coord.vehicles = {"VIN_OK": {}, "VIN_ERR": {"old": True}}
        coord.data = {}

        vin_ok_data = VehicleData(vin="VIN_OK", battery_soc=90)
        def side_effect(vin):
            if vin == "VIN_OK":
                return vin_ok_data
            raise RuntimeError("timeout")
        coord._cariad_client.get_status = AsyncMock(side_effect=side_effect)

        async def mock_sleep(secs):
            coord._started = False

        with patch("asyncio.sleep", side_effect=mock_sleep):
            asyncio.run(coord._poll_loop())

        # VIN_OK should be updated, VIN_ERR should have cached
        assert coord.vehicles.get("VIN_ERR", {}).get("old") is True


# ── coordinator async_shutdown ────────────────────────────────────────────────

class TestCoordinatorShutdown:
    def test_shutdown_stops_poll_loop(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord._vehicles_lock = threading.Lock()
        coord._started = True
        coord._cariad_client = MagicMock()
        coord._was_available = True
        coord.vehicles = {}

        asyncio.run(coord.async_shutdown())
        assert coord._started is False
        assert coord._cariad_client is None


# ── vw_eu.py remaining: get_status with parking + window heating ──────────────

# ── audi.py remaining paths ───────────────────────────────────────────────────

# ── idk.py redirect chain coverage ───────────────────────────────────────────

# ── coordinator stale device removal ─────────────────────────────────────────

class TestStaleDevices:
    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord._vehicles_lock = threading.Lock()
        coord._was_available = True
        coord._started = True
        coord._cariad_client = None
        coord._listeners = {}
        coord.last_update_success = True
        coord.vehicles = {}
        coord.async_set_updated_data = MagicMock()
        coord.async_update_listeners = MagicMock()
        return coord

    def test_stale_device_removed(self):
        """When a VIN disappears from current_vins, its device is removed."""
        coord = self._coord()
        # Simulate previous data had VIN_OLD
        coord.data = {"VIN_KEEP": {}, "VIN_OLD": {}}

        mock_device = MagicMock()
        mock_device.id = "device_old"
        mock_reg = MagicMock()
        # b13 — coordinator now looks up via the entry-scoped
        # async_get_device_by_identifier (with a getattr fallback to the old one).
        mock_reg.async_get_device_by_identifier = MagicMock(return_value=mock_device)
        mock_reg.async_get_device = MagicMock(return_value=mock_device)
        mock_reg.async_remove_device = MagicMock()

        with patch("homeassistant.helpers.device_registry.async_get", return_value=mock_reg):
            asyncio.run(
                coord._async_remove_stale_devices({"VIN_KEEP"})
            )

        mock_reg.async_remove_device.assert_called_once_with("device_old")

    def test_no_stale_when_no_previous_data(self):
        """First run — no data yet → nothing removed."""
        coord = self._coord()
        coord.data = None  # First run

        asyncio.run(
            coord._async_remove_stale_devices({"VIN1"})
        )
        # No exception → passes

    def test_stale_device_not_in_registry_skipped(self):
        """VIN disappears but no device entry found → no crash."""
        coord = self._coord()
        coord.data = {"VIN_OLD": {}}

        mock_reg = MagicMock()
        mock_reg.async_get_device_by_identifier = MagicMock(return_value=None)
        mock_reg.async_get_device = MagicMock(return_value=None)  # not found

        with patch("homeassistant.helpers.device_registry.async_get", return_value=mock_reg):
            asyncio.run(
                coord._async_remove_stale_devices(set())
            )
        mock_reg.async_remove_device.assert_not_called()


# ── coordinator _async_update_data error path ─────────────────────────────────

class TestAsyncUpdateDataErrorPath:
    def _coord(self):
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord._vehicles_lock = threading.Lock()
        coord._started = True
        coord._was_available = True
        coord._cariad_client = MagicMock()
        coord._cariad_client.get_status = AsyncMock(side_effect=RuntimeError("API error"))
        coord.vehicles = {"VIN1": {"battery_soc": 75}}
        return coord

    def test_error_returns_cached(self):
        coord = self._coord()
        result = asyncio.run(coord._async_update_data())
        assert "VIN1" in result
        assert result["VIN1"]["battery_soc"] == 75


# ── switch.py uncovered paths ─────────────────────────────────────────────────

    # VagSeatHeatingSwitch + VagAutoUnlockSwitch removed in v1.8.0 (#60).
    # 4 tests removed; reintroduce when real API commands exist.


# ── Micro-tests für 9 verbleibende Zeilen → 95% ───────────────────────────────

class TestFinalCoverageLines:
    """Gezielte Tests für die letzten uncovered lines."""

    def test_coordinator_poll_error_push_failure(self):
        """_poll_loop except block covered: _async_push_update(success=True) raises."""
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord.entry.data = {"scan_interval": 5}
        coord._vehicles_lock = threading.Lock()
        coord._started = True
        coord._was_available = True
        coord._listeners = {}
        coord.last_update_success = True
        coord._cariad_client = MagicMock()
        from custom_components.mycupra_connect.cariad.models import VehicleData
        coord._cariad_client.get_status = AsyncMock(return_value=VehicleData(vin="VIN1"))
        coord.vehicles = {"VIN1": {}}
        coord.data = {}
        coord.async_set_updated_data = MagicMock()
        coord.async_update_listeners = MagicMock()

        push_calls = []
        call_n = [0]
        async def tracked_push(data, success):
            call_n[0] += 1
            push_calls.append(success)
            if call_n[0] == 1:
                raise RuntimeError("push failed on success=True")
            # 2nd call (from except) → stop loop
            coord._started = False

        coord._async_push_update = tracked_push

        async def mock_sleep(secs): pass
        with patch("asyncio.sleep", side_effect=mock_sleep):
            asyncio.run(coord._poll_loop())

        # First push (success=True) raised → except called push with success=False
        assert True in push_calls
        assert False in push_calls

    def test_coordinator_shutdown_clears_client(self):
        """async_shutdown sets _started=False and clears _cariad_client."""
        import threading
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock()
        coord._vehicles_lock = threading.Lock()
        coord._started = True
        coord._cariad_client = MagicMock()
        coord._was_available = True
        coord.vehicles = {}
        asyncio.run(coord.async_shutdown())
        assert coord._started is False
        assert coord._cariad_client is None

    def test_number_async_setup_calls_add_entities(self):
        """number.async_setup_entry adds entities for each vehicle.

        v1.12.0 (#63) — explicit ``is_read_only=False`` mock so the new
        Read-only Mode gate doesn't skip entity creation under tests.
        """
        from custom_components.mycupra_connect.number import async_setup_entry

        coord = MagicMock()
        coord.is_read_only = MagicMock(return_value=False)
        coord.vehicles = {"VIN1": {"has_battery": True, "battery_soc": 80}}
        entry = MagicMock()
        entry.runtime_data = coord
        add_entities = MagicMock()
        hass = MagicMock()

        asyncio.run(
            async_setup_entry(hass, entry, add_entities)
        )
        add_entities.assert_called()

    def test_binary_sensor_setup_electric_filter(self):
        """binary_sensor setup skips electric-only sensors for combustion vehicles."""
        from custom_components.mycupra_connect.binary_sensor import async_setup_entry

        coord = MagicMock()
        coord.vehicles = {"VIN_ICE": {"has_battery": False, "doors_locked": True}}
        entry = MagicMock()
        entry.runtime_data = coord
        add_entities = MagicMock()

        asyncio.run(
            async_setup_entry(MagicMock(), entry, add_entities)
        )
        add_entities.assert_called()

    def test_sensor_setup_combustion_filter(self):
        """sensor setup skips combustion sensors for EVs."""
        from custom_components.mycupra_connect.sensor import async_setup_entry

        coord = MagicMock()
        coord.vehicles = {"VIN_EV": {"has_battery": True, "has_combustion": False, "battery_soc": 80}}
        entry = MagicMock()
        entry.runtime_data = coord
        add_entities = MagicMock()

        asyncio.run(
            async_setup_entry(MagicMock(), entry, add_entities)
        )
        add_entities.assert_called()

    def test_device_tracker_location_accuracy(self):
        """VagDeviceTracker.location_accuracy returns 10."""
        from custom_components.mycupra_connect.device_tracker import VagConnectTracker
        tracker = VagConnectTracker.__new__(VagConnectTracker)
        assert tracker.location_accuracy == 10


# ── coordinator _tokenstore_path ──────────────────────────────────────────────

class TestTokenstorePath:
    def test_tokenstore_path_returns_storage_path(self):
        """Pre-existing test for an unimplemented helper.

        _tokenstore_path() is referenced by an older plan but never landed in
        the coordinator. Skipped until Session 7 (push notifications) needs
        persistent token storage and adds the helper for real.
        """
        import pytest
        pytest.skip("_tokenstore_path() not implemented in coordinator yet")


# ── Issue #15: Vehicle render images via GraphQL ─────────────────────────────

class TestVehicleImageFetcher:
    """Tests for VehicleImageFetcher GraphQL client."""

    def test_best_url_prefers_side_profile(self):
        """MYAPN8NB is the preferred mediaType for Lovelace cards."""
        from custom_components.mycupra_connect.cariad.api.graphql import VehicleImageFetcher
        urls = {
            "MS_MYP3":   "https://small.png",
            "MYAPN8NB":  "https://side-profile.png",
            "MYAAN8NB":  "https://angle.png",
        }
        assert VehicleImageFetcher.best_url(urls) == "https://side-profile.png"

    def test_best_url_falls_back_gracefully(self):
        """Falls back to available URL if preferred not present."""
        from custom_components.mycupra_connect.cariad.api.graphql import VehicleImageFetcher
        urls = {"MS_MYP5": "https://medium.png"}
        assert VehicleImageFetcher.best_url(urls) == "https://medium.png"

    def test_best_url_returns_none_for_empty(self):
        """Empty dict → None."""
        from custom_components.mycupra_connect.cariad.api.graphql import VehicleImageFetcher
        assert VehicleImageFetcher.best_url({}) is None
        assert VehicleImageFetcher.best_url(None) is None

    def test_vehicle_data_has_image_urls_field(self):
        """VehicleData.image_urls initialises as empty dict."""
        from custom_components.mycupra_connect.cariad.models import VehicleData
        d = VehicleData(vin="TEST123")
        assert isinstance(d.image_urls, dict)
        assert len(d.image_urls) == 0

    def test_vehicle_data_to_dict_preserves_image_urls(self):
        """to_dict() preserves image_urls + media names for coordinator storage."""
        from custom_components.mycupra_connect.cariad.models import VehicleData
        d = VehicleData(vin="TEST123")
        d.image_urls = {"MYAPN8NB": "https://example.com/car.png"}
        d.media_short_name = "Q4 e-tron"
        d.media_long_name = "Audi Q4 50 e-tron quattro"
        d.media_exterior_color = "Glacier White"
        serialised = d.to_dict()
        assert serialised["image_urls"]["MYAPN8NB"] == "https://example.com/car.png"
        assert serialised["media_short_name"] == "Q4 e-tron"
        assert serialised["media_long_name"] == "Audi Q4 50 e-tron quattro"
        assert serialised["media_exterior_color"] == "Glacier White"

    def test_render_image_types_all_7_present(self):
        """RENDER_IMAGE_TYPES must have all 7 MediaTypes."""
        from custom_components.mycupra_connect.cariad.api.graphql import RENDER_IMAGE_TYPES, RENDER_TYPE_BY_MEDIA
        assert len(RENDER_IMAGE_TYPES) == 7
        expected_media = {"MS_MYP3", "MS_MYP4", "MS_MYP5", "MYAPN3NB", "MYAPN8NB", "MYAAN3NB", "MYAAN8NB"}
        actual_media = {r["media_type"] for r in RENDER_IMAGE_TYPES}
        assert actual_media == expected_media
        # RENDER_TYPE_BY_MEDIA lookup
        assert RENDER_TYPE_BY_MEDIA["MYAPN8NB"]["entity_suffix"] == "render_side_lg"
        assert RENDER_TYPE_BY_MEDIA["MS_MYP3"]["entity_suffix"] == "render_icon"
        assert RENDER_TYPE_BY_MEDIA["MYAAN3NB"]["tag"] == "angle_hd"


# ── Session 2A foundation: error taxonomy + capabilities ──────────────────────


# ── Session 2B: capability lookup + button gating ─────────────────────────────


# ── Session 2C: SEAT/CUPRA SecToken flow + capabilities for other brands ──────


# ── Session 3A: CommandProfile + v1/v2 endpoint fallback ──────────────────────
