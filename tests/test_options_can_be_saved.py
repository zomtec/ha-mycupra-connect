"""The options accept every stored interval."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from custom_components.mycupra_connect.config_flow import VagConnectOptionsFlow
from custom_components.mycupra_connect.const import (
    CONF_BRAND,
    CONF_SCAN_INTERVAL,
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
    """Send the form like the frontend."""
    form = await flow.async_step_init()
    return await flow.async_step_init(form["data_schema"](changes))


async def test_the_highest_interval_of_the_slider_can_be_saved() -> None:
    highest = VagConnectScanIntervalNumber(MagicMock(), MagicMock()).native_max_value
    result = await _submit(_flow(**{CONF_SCAN_INTERVAL: highest}))
    assert result["type"] == "create_entry"
    assert result["data"][CONF_SCAN_INTERVAL] == highest
