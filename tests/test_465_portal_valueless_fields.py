# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#465 (BooM80, VW Tiguan III MQB evo 2026) — portal value-less field visibility.

VW's EU Data Act export can ship a data point's NAME + capture timestamp but
omit the ``value`` (BooM80's official export: 10 field names, only 3 valued), so
the raw feed reads "complete" while most fields carry nothing. Nothing is broken
— the walker still drops a point with no value to surface — but the count of
delivered-empty names is now recorded so diagnostics / the portal-feed-health
sensor can say "VW sent nothing", not "we dropped it".
"""
from __future__ import annotations

from types import SimpleNamespace

from custom_components.mycupra_connect.binary_sensor import VagSourceConnectivitySensor

_TS = "2026-09-14T10:00:00Z"


# ── the walker classification ────────────────────────────────────────────────

# ── the connector's per-parse recording + cap ────────────────────────────────

# ── coordinator channel-status wiring ────────────────────────────────────────

# ── the portal-feed-health sensor's extra attributes ─────────────────────────

def _sensor(channel_status: dict) -> VagSourceConnectivitySensor:
    s = VagSourceConnectivitySensor.__new__(VagSourceConnectivitySensor)
    s._token = "eu_data_act"
    s._vin = "WVWZZZ5NZ00000001"
    s.coordinator = SimpleNamespace(
        data={"WVWZZZ5NZ00000001": {"channel_status": channel_status}}
    )
    return s


def test_sensor_surfaces_field_delivery_attributes() -> None:
    s = _sensor({"eu_data_act": {
        "armed": True, "active": True, "failover": False,
        "active_values": 3, "total_values": 3, "last_active": _TS,
        "portal_health": "ok", "minutes_since_last_snapshot": 7,
        "fields_with_values": 3, "fields_delivered_without_values": 7,
        "valueless_field_names": ["battery_state_report.charge_power"],
    }})
    a = s._platform_attributes()
    assert a["fields_with_values"] == 3
    assert a["fields_delivered_without_values"] == 7
    assert a["valueless_field_names"] == ["battery_state_report.charge_power"]
    assert a["portal_health"] == "ok"  # existing attrs still present


def test_sensor_omits_field_delivery_when_absent() -> None:
    # a non-portal channel (no field-delivery keys) must not gain empty attrs.
    s = _sensor({"eu_data_act": {
        "armed": True, "active": False, "failover": False,
        "active_values": 0, "total_values": 0, "last_active": None,
    }})
    a = s._platform_attributes() or {}
    assert "fields_with_values" not in a
    assert "valueless_field_names" not in a
