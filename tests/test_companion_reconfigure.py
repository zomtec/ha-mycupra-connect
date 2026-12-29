"""The address and the add-on token of a companion entry can be changed later."""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.mycupra_connect import _async_update_listener
from custom_components.mycupra_connect.config_flow import VagConnectConfigFlow
from custom_components.mycupra_connect.const import (
    CONF_ADB_HOST,
    CONF_ADB_PORT,
    CONF_BRAND,
    CONF_COMPANION_ADDON_TOKEN,
    CONF_COMPANION_USE_ADDON,
    CONF_COMPANION_USE_RELAY,
    CONF_PASSWORD,
    CONF_SPIN,
    CONF_STRATEGY,
    CONF_USERNAME,
    CONF_VIN,
    DEFAULT_ADB_PORT,
    DEFAULT_COMPANION_ADDON_PORT,
    STRATEGY_COMPANION_ADB,
)

_COMPONENT = (
    Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"
)
_DATA = {
    CONF_STRATEGY: STRATEGY_COMPANION_ADB,
    CONF_BRAND: "cupra",
    CONF_VIN: "WVGZZZ1KZAW123456",
    CONF_SPIN: "",
    CONF_ADB_HOST: "192.0.2.1",
    CONF_ADB_PORT: DEFAULT_COMPANION_ADDON_PORT,
    CONF_COMPANION_USE_ADDON: True,
    CONF_COMPANION_ADDON_TOKEN: "stored-token",
    CONF_COMPANION_USE_RELAY: False,
    "kept_by_the_coordinator": 1,
}
_FIELDS = {
    CONF_ADB_HOST,
    CONF_ADB_PORT,
    CONF_COMPANION_USE_ADDON,
    CONF_COMPANION_ADDON_TOKEN,
}
_NEW_ADDRESS = {
    CONF_ADB_HOST: " 192.0.2.7 ",
    CONF_ADB_PORT: DEFAULT_COMPANION_ADDON_PORT,
    CONF_COMPANION_USE_ADDON: True,
}


def _flow(*, loaded: bool = False, **data: Any) -> tuple[Any, Any]:
    """Return a reconfigure flow and its entry, with Home Assistant faked."""
    entry = SimpleNamespace(
        entry_id="eid", data=MappingProxyType({**_DATA, **data}), options={}
    )
    hass = MagicMock()
    hass.config_entries.async_reload = AsyncMock()

    def update(target: Any, **changes: Any) -> None:
        for key, value in changes.items():
            setattr(target, key, value)

    hass.config_entries.async_update_entry.side_effect = update
    hass.config_entries.async_get_entry.return_value = entry
    hass.config_entries.async_get_known_entry.return_value = entry
    if loaded:
        entry.runtime_data = SimpleNamespace(
            entry=entry, hass=hass, async_request_refresh=AsyncMock()
        )
    flow = VagConnectConfigFlow()
    flow.hass = hass
    flow.context = {"source": "reconfigure", "entry_id": "eid"}
    flow._companion_probe = AsyncMock(return_value=(True, ""))
    return flow, entry


async def test_a_companion_entry_shows_the_phone_connection() -> None:
    flow, _ = _flow()
    result = await flow.async_step_reconfigure()
    assert result["step_id"] == "reconfigure_companion"
    fields = {str(key): key for key in result["data_schema"].schema}
    assert set(fields) == _FIELDS
    assert fields[CONF_ADB_HOST].default() == "192.0.2.1"
    assert fields[CONF_ADB_PORT].default() == DEFAULT_COMPANION_ADDON_PORT
    assert fields[CONF_COMPANION_USE_ADDON].default() is True


async def test_the_form_never_shows_the_stored_token() -> None:
    flow, _ = _flow()
    result = await flow.async_step_reconfigure()
    token = next(
        k for k in result["data_schema"].schema if k == CONF_COMPANION_ADDON_TOKEN
    )
    assert token.default() == ""
    assert token.description is None


async def test_a_cloud_entry_keeps_the_credentials_form() -> None:
    flow, _ = _flow(
        **{CONF_STRATEGY: None, CONF_USERNAME: "a@example.com", CONF_PASSWORD: "x"}
    )
    assert (await flow.async_step_reconfigure())["step_id"] == "reconfigure"


async def test_a_new_address_changes_only_the_connection() -> None:
    flow, entry = _flow()
    result = await flow.async_step_reconfigure_companion(_NEW_ADDRESS)
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**_DATA, CONF_ADB_HOST: "192.0.2.7"}
    flow._companion_probe.assert_awaited_once_with(
        "cupra",
        "192.0.2.7",
        DEFAULT_COMPANION_ADDON_PORT,
        use_addon=True,
        addon_token="stored-token",
    )
    changes = flow.hass.config_entries.async_update_entry.call_args.kwargs
    assert set(changes) == {"data"}
    flow.hass.config_entries.async_schedule_reload.assert_called_once_with("eid")


async def test_a_new_token_replaces_the_stored_one() -> None:
    flow, entry = _flow()
    await flow.async_step_reconfigure_companion(
        {**_NEW_ADDRESS, CONF_COMPANION_ADDON_TOKEN: " new-token "}
    )
    assert entry.data[CONF_COMPANION_ADDON_TOKEN] == "new-token"
    assert flow._companion_probe.call_args.kwargs["addon_token"] == "new-token"


async def test_the_switch_to_the_addon_uses_its_port() -> None:
    flow, entry = _flow(
        **{
            CONF_COMPANION_USE_ADDON: False,
            CONF_COMPANION_ADDON_TOKEN: "",
            CONF_ADB_PORT: DEFAULT_ADB_PORT,
        }
    )
    await flow.async_step_reconfigure_companion(
        {
            CONF_ADB_HOST: "192.0.2.7",
            CONF_ADB_PORT: DEFAULT_ADB_PORT,
            CONF_COMPANION_USE_ADDON: True,
            CONF_COMPANION_ADDON_TOKEN: "new-token",
        }
    )
    assert entry.data[CONF_COMPANION_USE_ADDON] is True
    assert entry.data[CONF_ADB_PORT] == DEFAULT_COMPANION_ADDON_PORT


async def test_data_written_during_the_check_is_kept() -> None:
    flow, entry = _flow()

    async def probe(*_args: Any, **_kwargs: Any) -> tuple[bool, str]:
        entry.data = MappingProxyType({**entry.data, "kept_by_the_coordinator": 2})
        return True, ""

    flow._companion_probe = probe
    await flow.async_step_reconfigure_companion(_NEW_ADDRESS)
    assert entry.data["kept_by_the_coordinator"] == 2


@pytest.mark.parametrize(
    ("stored", "user_input", "error"),
    [
        ({}, {CONF_ADB_HOST: " "}, "companion_host_required"),
        ({CONF_COMPANION_ADDON_TOKEN: ""}, {}, "companion_addon_token_required"),
    ],
)
async def test_missing_input_is_refused_before_the_check(
    stored: dict[str, Any], user_input: dict[str, Any], error: str
) -> None:
    flow, entry = _flow(**stored)
    result = await flow.async_step_reconfigure_companion({**_NEW_ADDRESS, **user_input})
    assert result["errors"] == {"base": error}
    assert entry.data == {**_DATA, **stored}
    flow._companion_probe.assert_not_awaited()


async def test_an_unreachable_phone_changes_nothing() -> None:
    flow, entry = _flow()
    flow._companion_probe.return_value = (False, "companion_cannot_connect")
    result = await flow.async_step_reconfigure_companion(_NEW_ADDRESS)
    assert result["errors"] == {"base": "companion_cannot_connect"}
    host = next(k for k in result["data_schema"].schema if k == CONF_ADB_HOST)
    assert host.default() == _NEW_ADDRESS[CONF_ADB_HOST]
    assert entry.data == _DATA
    flow.hass.config_entries.async_schedule_reload.assert_not_called()


async def test_an_agent_entry_has_no_address_to_change() -> None:
    flow, _ = _flow(**{CONF_COMPANION_USE_RELAY: True})
    result = await flow.async_step_reconfigure()
    assert result["type"] == "abort"
    assert result["reason"] == "companion_agent_no_address"


async def test_the_change_does_not_start_a_read_on_the_old_address() -> None:
    """The update listener would otherwise poll the old phone during the reload."""
    flow, entry = _flow(loaded=True)
    await flow.async_step_reconfigure_companion(_NEW_ADDRESS)
    assert entry.data[CONF_ADB_HOST] == "192.0.2.7"
    await _async_update_listener(flow.hass, entry)
    entry.runtime_data.async_request_refresh.assert_not_awaited()


@pytest.mark.parametrize(
    "path",
    [
        _COMPONENT / "strings.json",
        *sorted((_COMPONENT / "translations").glob("*.json")),
    ],
    ids=lambda path: path.name,
)
def test_every_field_and_reason_has_a_text(path: Path) -> None:
    config = json.loads(path.read_text(encoding="utf-8"))["config"]
    step = config["step"]["reconfigure_companion"]
    assert set(step["data"]) == _FIELDS
    assert config["abort"]["companion_agent_no_address"]
