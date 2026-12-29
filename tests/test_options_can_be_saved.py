"""The options accept every stored interval and really clear a stored key."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from custom_components.mycupra_connect.config_flow import VagConnectOptionsFlow
from custom_components.mycupra_connect.const import (
    CONF_ABRP_API_KEY,
    CONF_ABRP_ENABLE,
    CONF_ABRP_USER_TOKEN,
    CONF_BRAND,
    CONF_SCAN_INTERVAL,
    CONF_SPRITMONITOR,
    CONF_STRATEGY,
    STRATEGY_COMPANION_ADB,
)
from custom_components.mycupra_connect.number import VagConnectScanIntervalNumber

_VIN = "WVGZZZ1KZAW123456"


def _flow(**data: Any) -> Any:
    entry = SimpleNamespace(
        entry_id="eid",
        data={CONF_BRAND: "cupra", CONF_STRATEGY: STRATEGY_COMPANION_ADB, **data},
        options={},
        runtime_data=SimpleNamespace(vehicles={_VIN: {}}),
    )
    flow = VagConnectOptionsFlow(entry)
    flow.hass = MagicMock()
    return flow


async def _submit(flow: Any, **changes: Any) -> Any:
    """Send the form like the frontend: emptied text fields are left out."""
    form = await flow.async_step_init()
    return await flow.async_step_init(form["data_schema"](changes))


async def test_the_highest_interval_of_the_slider_can_be_saved() -> None:
    highest = VagConnectScanIntervalNumber(MagicMock(), MagicMock()).native_max_value
    result = await _submit(_flow(**{CONF_SCAN_INTERVAL: highest}))
    assert result["type"] == "create_entry"
    assert result["data"][CONF_SCAN_INTERVAL] == highest


async def test_emptied_abrp_keys_are_cleared() -> None:
    flow = _flow(**{CONF_ABRP_API_KEY: "key", CONF_ABRP_USER_TOKEN: "token"})
    result = await _submit(flow)
    assert result["data"][CONF_ABRP_API_KEY] == ""
    assert result["data"][CONF_ABRP_USER_TOKEN] == ""


async def test_abrp_cannot_stay_on_without_its_keys() -> None:
    stored = {
        CONF_ABRP_API_KEY: "key",
        CONF_ABRP_USER_TOKEN: "token",
        CONF_ABRP_ENABLE: True,
    }
    result = await _submit(_flow(**stored))
    assert result["errors"] == {"base": "abrp_credentials_required"}


@pytest.mark.parametrize("key", [CONF_ABRP_API_KEY, CONF_ABRP_USER_TOKEN])
async def test_a_stored_key_is_shown_in_the_form(key: str) -> None:
    form = await _flow(**{key: "stored"}).async_step_init()
    field = next(field for field in form["data_schema"].schema if field == key)
    assert field.description == {"suggested_value": "stored"}


async def test_an_emptied_spritmonitor_token_switches_the_log_off() -> None:
    flow = _flow(**{CONF_SPRITMONITOR: {"token": "token", "cars": {}}})
    form = await flow.async_step_spritmonitor()
    with patch.object(flow, "_spritmonitor_save") as save:
        await flow.async_step_spritmonitor(form["data_schema"]({}))
    save.assert_called_once_with(None)
