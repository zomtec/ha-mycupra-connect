# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-source connectivity binary_sensors (#1286) — which read channels a car is
connected to, active vs standby, how many of its readings each source provides.

Brand-agnostic: driven off the coordinator's armed-channel enumeration + the
per-field provenance (field_sources) that the multi-channel merge already writes.
The Škoda official channel is a FAILOVER whose data wears the brand token, so it is
reported as an armed standby source with no live count.
"""
from __future__ import annotations

from types import SimpleNamespace

from custom_components.mycupra_connect.binary_sensor import VagSourceConnectivitySensor

VIN = "TMBEL9NEXP1000001"


# ── armed-channel enumeration ───────────────────────────────────────────────

# ── channel-status computation ──────────────────────────────────────────────

# ── the sensor ──────────────────────────────────────────────────────────────

def _sensor(token: str, channel_status: dict) -> VagSourceConnectivitySensor:
    s = VagSourceConnectivitySensor.__new__(VagSourceConnectivitySensor)
    s._token = token
    s._vin = VIN
    s.coordinator = SimpleNamespace(data={VIN: {"channel_status": channel_status}})
    return s


def test_sensor_on_when_armed_attrs_reflect_active() -> None:
    s = _sensor("skoda", {"skoda": {
        "armed": True, "active": True, "failover": False,
        "active_values": 12, "total_values": 40, "last_active": "2026-09-01T00:00:00Z",
    }})
    assert s.is_on is True
    a = s._platform_attributes()
    assert a["status"] == "active"
    assert a["active_entities"] == 12 and a["total_entities"] == 40


def test_sensor_standby_failover_label() -> None:
    s = _sensor("skoda_official", {"skoda_official": {
        "armed": True, "active": False, "failover": True, "active_values": None,
        "total_values": 40, "last_active": None,
    }})
    assert s.is_on is True
    assert s._platform_attributes()["status"] == "standby (failover)"
    # no live count for the failover
    assert "active_entities" not in s._platform_attributes()


def test_sensor_state_unknown_when_channel_gone() -> None:
    # token not in status → no longer armed → is_on None (HA state "unknown",
    # not "unavailable" and not a misleading "off")
    s = _sensor("tibber", {})
    assert s.is_on is None
    assert s._platform_attributes() is None
