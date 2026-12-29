"""Companion entities keep their own unique-id namespace: ``{vin}_companion_{key}``."""
from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.mycupra_connect.const import vehicle_unique_id

VIN = "WVGZZZTEST0000001"


def test_vehicle_unique_id_namespace() -> None:
    assert vehicle_unique_id(VIN, "battery_soc") == f"{VIN}_companion_battery_soc"


def test_no_companion_entity_key_carries_the_infix_again() -> None:
    """The helper adds the infix; a key starting with it would double it."""
    from custom_components.mycupra_connect.button import (
        VagCompanionForceRefreshButton,
        VagCompanionResetButton,
    )
    from custom_components.mycupra_connect.sensor import VagCompanionChargeModeSensor

    coord = MagicMock()
    coord.data = {VIN: {}}
    for cls in (VagCompanionResetButton, VagCompanionForceRefreshButton,
                VagCompanionChargeModeSensor):
        uid = cls(coord, VIN).unique_id
        assert "_companion_companion_" not in uid, uid
    assert VagCompanionResetButton(coord, VIN).unique_id == f"{VIN}_companion_reset_button"
