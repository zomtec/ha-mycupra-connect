# SPDX-License-Identifier: AGPL-3.0-or-later
"""volkswagen.de values carry their own capture time as ``data_captured_at``.

The vw.de status bodies are the car's last upload, not a live reading. A parked
car answers every poll with the same values and the same
``carCapturedTimestamp``, so the poll time says nothing about the age of a
value: a battery level read a minute ago may have been measured hours earlier,
before the car was plugged in. Until now the channel counted as a live read and
its entities carried no capture time; the stamp only reached ``last_seen_at``,
the newest of all blocks for the whole car.

The mappers now record each block's stamp for the values that block set, the
merge carries it with the value, and the entity shows it like a portal value.
The bodies below have the shape seen on an MBB e-Golf, whose ``charging/status``
is refused with ``4004 missingUserConsent`` and whose battery level therefore
comes from ``fuel/status``. Numbers, times and the VIN are invented.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock


VIN = "WVWZZZAUZFW000000"

class TestSensorAttributes:
    def _attrs(self, vehicle: dict[str, object]) -> dict[str, Any]:
        from custom_components.mycupra_connect.sensor import (
            VagConnectSensor,
            VagSensorDescription,
        )
        coord = MagicMock()
        coord.data = {VIN: vehicle}
        coord.vehicles = coord.data
        coord.is_read_only = MagicMock(return_value=False)
        coord.last_update_success = True
        desc = VagSensorDescription(key="battery_level", data_key="battery_soc")
        return VagConnectSensor(coord, VIN, desc).extra_state_attributes or {}

    def test_an_unstamped_vwde_value_gets_nothing(self) -> None:
        # No stamp means no evidence either way, and vw.de has no dataset floor
        # to name, so the entity stays as it was before stamps existed.
        attrs = self._attrs({
            "vin": VIN, "battery_soc": 57,
            "field_sources": {"battery_soc": "website_authproxy"},
        })
        assert "data_captured_at" not in attrs
        assert "freshness_source" not in attrs
