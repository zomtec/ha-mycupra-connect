"""The integration reads the brand app on a phone and nothing else.

The cloud clients of the original are gone. These tests pin what replaced
their share of the setup, the services and the clean-up of controls.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from homeassistant.exceptions import ServiceValidationError

from custom_components.mycupra_connect import (
    _async_update_listener,
    _register_services,
    entity_base,
)
from custom_components.mycupra_connect.cariad.exceptions import VehicleCommandError
from custom_components.mycupra_connect.cariad.models import VehicleData
from custom_components.mycupra_connect.companion import CompanionClient
from custom_components.mycupra_connect.const import (
    CONF_ADB_HOST,
    CONF_BRAND,
    CONF_COMPANION_USE_RELAY,
    CONF_STRATEGY,
    CONF_VIN,
    DOMAIN,
    STRATEGY_COMPANION_ADB,
)
from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
VIN = "VSSZZZTEST0000001"
HOST = "192.0.2.10"


def _coordinator(brand: str = "cupra") -> Any:
    coordinator = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coordinator.hass = MagicMock()
    coordinator.entry = MagicMock()
    coordinator.entry.entry_id = "e1"
    coordinator.entry.data = {
        CONF_BRAND: brand,
        CONF_STRATEGY: STRATEGY_COMPANION_ADB,
        CONF_VIN: VIN,
        CONF_ADB_HOST: HOST,
    }
    coordinator.entry.options = {}
    coordinator._vehicles_lock = threading.Lock()
    coordinator._cariad_client = None
    coordinator.vehicles = {VIN: {"vin": VIN}}
    return coordinator


# ── nothing of the cloud is left ────────────────────────────────────────────


def test_only_the_adb_library_is_required() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert [r.split(">=")[0] for r in manifest["requirements"]] == ["adb-shell"]
    assert manifest["iot_class"] == "local_polling"


def test_no_module_of_a_cloud_client_is_left() -> None:
    packages = {p.parent.name for p in (ROOT / "cariad").rglob("*.py")}
    assert packages == {"cariad", "api"}
    assert {p.name for p in (ROOT / "cariad" / "api").glob("*.py")} == {
        "__init__.py",
        "graphql.py",
    }


def test_the_export_services_are_gone_everywhere() -> None:
    gone = {
        "request_historical_export",
        "import_historical_export",
        "import_export_file",
        "cancel_historical_export",
    }
    hass = MagicMock()
    hass.data = {}
    _register_services(hass)
    registered = {call.args[1] for call in hass.services.async_register.call_args_list}
    assert registered
    described = set(
        yaml.safe_load((ROOT / "services.yaml").read_text(encoding="utf-8"))
    )
    translated = set(
        json.loads((ROOT / "strings.json").read_text(encoding="utf-8"))["services"]
    )
    assert not gone & (registered | described | translated)


# ── setup ───────────────────────────────────────────────────────────────────


def test_a_failed_setup_is_reported_without_the_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    coordinator = _coordinator()
    client = MagicMock()
    client.authenticate = AsyncMock(side_effect=OSError(f"no route to {HOST}"))
    with (
        patch(
            "custom_components.mycupra_connect.companion.CompanionClient",
            return_value=client,
        ),
        caplog.at_level(logging.DEBUG),
    ):
        assert asyncio.run(coordinator.async_setup()) is False
    assert "setup failed: OSError" in caplog.text
    assert HOST not in caplog.text
    assert VIN not in caplog.text


def test_a_failing_relay_registration_is_a_failed_setup_too() -> None:
    """Home Assistant retries it, like any other failed connection."""
    coordinator = _coordinator()
    coordinator.entry.data[CONF_COMPANION_USE_RELAY] = True
    with patch(
        "custom_components.mycupra_connect.companion.relay.register_relay",
        side_effect=RuntimeError,
    ):
        assert asyncio.run(coordinator.async_setup()) is False


def test_an_option_change_is_applied_without_a_reload() -> None:
    coordinator = SimpleNamespace(
        async_request_refresh=AsyncMock(), _self_entry_write_fp=None
    )
    entry = SimpleNamespace(
        entry_id="e1",
        data={CONF_BRAND: "cupra", "scan_interval": 5},
        options={"scan_interval": 10},
        runtime_data=coordinator,
    )
    hass = MagicMock()
    hass.config_entries.async_reload = AsyncMock()
    asyncio.run(_async_update_listener(hass, entry))
    hass.config_entries.async_reload.assert_not_awaited()
    written = hass.config_entries.async_update_entry.call_args.kwargs
    assert written["data"]["scan_interval"] == 10


# ── services ────────────────────────────────────────────────────────────────


def _handlers(coordinator: Any) -> dict[str, Any]:
    entry = MagicMock()
    entry.runtime_data = coordinator
    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_entries = MagicMock(return_value=[entry])
    _register_services(hass)
    return {c.args[1]: c.args[2] for c in hass.services.async_register.call_args_list}


@pytest.mark.parametrize("service", ["lock", "unlock"])
def test_the_lock_services_reach_the_coordinator(service: str) -> None:
    coordinator = _coordinator("volkswagen")
    method = AsyncMock()
    setattr(coordinator, f"async_{service}", method)
    asyncio.run(_handlers(coordinator)[service](SimpleNamespace(data={"vin": VIN})))
    method.assert_awaited_once_with(VIN)


def test_a_command_to_cupra_says_the_app_is_not_verified() -> None:
    coordinator = _coordinator("cupra")
    coordinator.async_lock = AsyncMock()
    with pytest.raises(ServiceValidationError) as raised:
        asyncio.run(_handlers(coordinator)["lock"](SimpleNamespace(data={"vin": VIN})))
    assert raised.value.translation_key == "read_only_app_unverified"
    coordinator.async_lock.assert_not_awaited()


# ── command errors ──────────────────────────────────────────────────────────


def _dispatch(error: Exception) -> Exception:
    coordinator = _coordinator("volkswagen")
    coordinator._cariad_client = MagicMock()
    coordinator._cariad_client.command_start_climate = AsyncMock(side_effect=error)
    with pytest.raises(Exception) as raised:  # noqa: PT011 - the caller checks the type
        asyncio.run(coordinator._dispatch_cmd_locked(VIN, "command_start_climate"))
    return raised.value


def test_a_refusal_keeps_the_translation_of_its_cause() -> None:
    cause = Exception()
    cause.translation_key = "read_only_app_unverified"  # type: ignore[attr-defined]
    refusal = VehicleCommandError("start_climate", "not verified")
    refusal.__cause__ = cause
    error = _dispatch(refusal)
    assert isinstance(error, ServiceValidationError)
    assert error.translation_key == "read_only_app_unverified"


def test_an_unexpected_error_stays_itself_and_is_logged_by_class(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert isinstance(_dispatch(RuntimeError(f"broken at {HOST}")), RuntimeError)
    assert "failed: RuntimeError" in caplog.text
    assert HOST not in caplog.text


# ── held source and controls ────────────────────────────────────────────────


def test_a_failing_held_source_keeps_the_reading_of_the_phone() -> None:
    coordinator = _coordinator()
    held = MagicMock()
    coordinator._held_supplier = MagicMock(return_value=("drivepulse", held))
    primary = VehicleData(vin=VIN, battery_soc=70)
    with patch(
        "custom_components.mycupra_connect.cariad._channel_merge.gather_and_merge",
        AsyncMock(side_effect=RuntimeError),
    ):
        merged = asyncio.run(coordinator._merge_supplementary(VIN, primary))
    assert merged.battery_soc == 70
    assert merged.source_channel == "companion_adb"
    held.close.assert_called_once_with()


@pytest.mark.parametrize(("owner", "removed"), [("e1", True), ("other", False)])
def test_controls_the_phone_cannot_send_are_removed(owner: str, removed: bool) -> None:
    coordinator = _coordinator("volkswagen")
    coordinator._cariad_client = MagicMock(spec=CompanionClient)
    coordinator._cariad_client.supports_command = MagicMock(return_value=False)
    registry = MagicMock()
    registry.async_get_entity_id = MagicMock(
        side_effect=lambda _platform, _domain, uid: (
            "number.car_min_soc" if uid == f"{VIN}_companion_min_soc" else None
        )
    )
    registry.async_get.return_value = SimpleNamespace(config_entry_id=owner)
    with patch(
        "homeassistant.helpers.entity_registry.async_get", return_value=registry
    ):
        entity_base.drop_unsendable_controls(MagicMock(), coordinator, "number", VIN)
    assert [c.args[0] for c in registry.async_remove.call_args_list] == (
        ["number.car_min_soc"] if removed else []
    )
