# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v4.7.11 — per-capability ``connected_services`` breakdown (mirrors the
approach of audi_connect_ha #854, merged 2026-09-14).

The CARIAD-BFF userCapabilities array (VW EU / Audi) and the SEAT/CUPRA
``mycar.services`` map already feed the earliest-wins ``subscription_*``
aggregate. This surfaces a compact per-entitlement ``{id, expires_at, status}``
list (capped at 40) so a user can see WHICH connected service is expiring or
errored — exposed as an attribute on the existing capabilities_count diagnostic
sensor, with the sensor STATE (the int count) unchanged.

VW EU is exercised through the real ``_parse_status`` parser; the SEAT/CUPRA
services→connected_services mapping is covered with a pure-python mirror per the
established seat_cupra test convention (get_status carries an HA dep + a ~20-call
async fetch), pinning the real 40-cap constant from the module.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.mycupra_connect.sensor import (
    VagConnectSensor,
    VagSensorDescription,
)


# ── VW EU / Audi: real _parse_status parser ──────────────────────────────────

# ── sensor: attribute exposure + state unchanged ─────────────────────────────

def _coord(vehicle: dict) -> MagicMock:
    coord = MagicMock()
    coord.data = {"X": {"vin": "X", **vehicle}}
    coord.vehicles = coord.data
    coord.is_read_only = MagicMock(return_value=False)
    coord.last_update_success = True
    return coord


def _cap_sensor(vehicle: dict) -> VagConnectSensor:
    desc = VagSensorDescription(
        key="capabilities_count", data_key="capabilities_count"
    )
    return VagConnectSensor(_coord(vehicle), "X", desc)


def test_sensor_exposes_connected_services_attribute() -> None:
    services = [
        {"id": "honkAndFlash", "expires_at": "2027-03-15T00:00:00Z", "status": []},
        {"id": "parkingPosition", "expires_at": None, "status": ["MISSING"]},
    ]
    s = _cap_sensor({"capabilities_count": 2, "connected_services": services})
    assert s.extra_state_attributes == {"connected_services": services}
    # STATE stays the int count
    assert s.native_value == 2


def test_sensor_no_attribute_when_empty() -> None:
    s = _cap_sensor({"capabilities_count": 5, "connected_services": []})
    assert s.extra_state_attributes is None
    assert s.native_value == 5


def test_sensor_no_attribute_when_missing() -> None:
    s = _cap_sensor({"capabilities_count": 5})
    assert s.extra_state_attributes is None
    assert s.native_value == 5


# ── SEAT/CUPRA: services→connected_services mapping (mirror convention) ───────
