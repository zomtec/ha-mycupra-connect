"""Device diagnostics: one car's slice of the config-entry diagnostics."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from custom_components.mycupra_connect.cariad._util import mask_vin
from custom_components.mycupra_connect.const import DOMAIN

VIN = "WVWZZZAUZ1234567"


def test_device_diagnostics_slices_to_one_vin() -> None:
    from custom_components.mycupra_connect import diagnostics as diag_mod

    masked = mask_vin(VIN)
    other = mask_vin("WVWZZZOTHER99999X")
    full = {
        "config": {"brand": "cupra"},
        "options": {},
        "vehicles": {masked: {"soc": 50}, other: {"soc": 90}},
        "last_update_success": True,
        "polling_active": True,
    }
    device = SimpleNamespace(identifiers={(DOMAIN, VIN)})
    with patch.object(
        diag_mod,
        "async_get_config_entry_diagnostics",
        MagicMock(return_value=_afut(full)),
    ):
        out = asyncio.run(
            diag_mod.async_get_device_diagnostics(MagicMock(), MagicMock(), device)
        )
    assert out["device_vin_masked"] == masked
    assert out["vehicles"] == {masked: {"soc": 50}}  # other VIN not included
    assert out["vehicle_count"] == 1
    assert out["polling_active"] is True


def test_device_diagnostics_settings_device_gets_no_slice() -> None:
    from custom_components.mycupra_connect import diagnostics as diag_mod

    device = SimpleNamespace(identifiers={(DOMAIN, "entryid_settings")})
    with patch.object(
        diag_mod,
        "async_get_config_entry_diagnostics",
        MagicMock(return_value=_afut({"config": {}, "options": {}})),
    ):
        out = asyncio.run(
            diag_mod.async_get_device_diagnostics(MagicMock(), MagicMock(), device)
        )
    assert "device_note" in out
    assert "vehicles" not in out


def _afut(value):
    async def _coro():
        return value

    return _coro()
