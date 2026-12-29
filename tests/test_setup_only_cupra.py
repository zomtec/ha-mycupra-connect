"""A car can only be set up as a CUPRA that is read through a phone."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.data_entry_flow import AbortFlow

from custom_components.mycupra_connect.config_flow import (
    VagConnectConfigFlow,
    VagConnectOptionsFlow,
)
from custom_components.mycupra_connect.const import (
    CONF_ADB_HOST,
    CONF_BRAND,
    CONF_COMPANION_USE_ADDON,
    CONF_DRIVEPULSE_LINKS,
    CONF_SPIN,
    CONF_STRATEGY,
    CONF_VIN,
    STRATEGY_COMPANION_ADB,
)

_COMPONENT = (
    Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"
)
_FILES = [
    _COMPONENT / "strings.json",
    *sorted((_COMPONENT / "translations").glob("*.json")),
]
_VIN = "WVGZZZ1KZAW123456"


def _flow() -> Any:
    flow = VagConnectConfigFlow()
    flow.hass = MagicMock()
    flow._companion_probe = AsyncMock(return_value=(True, ""))
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = MagicMock()
    return flow


def _fields(result: Any) -> set[str]:
    return {str(key) for key in result["data_schema"].schema}


def _text(path: Path) -> dict[str, Any]:
    text: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return text


async def _options_fields() -> set[str]:
    """Return every field the options can show at the same time."""
    entry = SimpleNamespace(
        entry_id="eid",
        data={
            CONF_BRAND: "cupra",
            CONF_STRATEGY: STRATEGY_COMPANION_ADB,
            CONF_COMPANION_USE_ADDON: True,
            CONF_DRIVEPULSE_LINKS: {_VIN: "device"},
        },
        options={},
        runtime_data=SimpleNamespace(vehicles={_VIN: {}}),
    )
    flow = VagConnectOptionsFlow(entry)
    flow.hass = MagicMock()
    flow._obd_source_device_ids = lambda: {"device"}
    with patch(
        "custom_components.mycupra_connect.config_flow.any_source_sensor_present",
        return_value=True,
    ):
        return _fields(await flow.async_step_init())


async def test_adding_the_integration_opens_the_phone_form() -> None:
    result = await _flow().async_step_user()
    assert result["type"] == "form"
    assert result["step_id"] == "companion_adb"
    assert not {CONF_BRAND, CONF_SPIN} & _fields(result)


async def test_a_new_entry_is_a_cupra() -> None:
    flow = _flow()
    result = await flow.async_step_companion_adb(
        {CONF_ADB_HOST: "192.0.2.1", CONF_VIN: _VIN.lower()}
    )
    assert result["type"] == "create_entry"
    assert result["data"][CONF_BRAND] == "cupra"
    assert result["data"][CONF_STRATEGY] == STRATEGY_COMPANION_ADB
    assert CONF_SPIN not in result["data"]
    flow.async_set_unique_id.assert_awaited_once_with(f"companion_cupra_{_VIN}")


async def test_a_car_can_only_be_added_once() -> None:
    flow = _flow()
    flow._abort_if_unique_id_configured.side_effect = AbortFlow("already_configured")
    with pytest.raises(AbortFlow, match="already_configured"):
        await flow.async_step_companion_adb(
            {CONF_ADB_HOST: "192.0.2.1", CONF_VIN: _VIN}
        )
    flow.async_set_unique_id.assert_awaited_once_with(f"companion_cupra_{_VIN}")


@pytest.mark.parametrize("path", _FILES, ids=lambda path: path.name)
async def test_the_texts_match_the_forms(path: Path) -> None:
    text = _text(path)
    steps = text["config"]["step"]
    assert set(steps) == {"companion_adb", "reconfigure"}
    setup = await _flow().async_step_user()
    assert set(steps["companion_adb"]["data"]) == _fields(setup)
    options = text["options"]["step"]["init"]
    assert set(options["data"]) == await _options_fields()
    assert set(options["data_description"]) <= set(options["data"])


@pytest.mark.parametrize("path", _FILES, ids=lambda path: path.name)
def test_every_error_and_reason_has_a_text(path: Path) -> None:
    source = (_COMPONENT / "config_flow.py").read_text(encoding="utf-8")
    text = _text(path)
    for section in ("config", "options"):
        for key in text[section]["error"]:
            assert f'"{key}"' in source, f"{section}.error.{key} is not used"
    known = {**text["config"]["error"], **text["options"]["error"]}
    for key in (
        "companion_host_required",
        "companion_addon_token_required",
        "companion_agent_token_too_short",
        "companion_agent_token_weak",
        "companion_cannot_connect",
        "companion_needs_addon",
        "companion_app_not_found",
        "abrp_credentials_required",
    ):
        assert known[key]
