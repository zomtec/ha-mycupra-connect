# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v4.7.8 — Porsche login 1:1 with the reference client (settle delay + plain
library User-Agent), the lifecycle fixes around it (dead refresh token → reauth,
solved-captcha hand-over hygiene, "session expired" repair that finally clears),
and the Scout/merge corrections shipped in the same release.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.mycupra_connect.cariad import _channel_merge as merge_mod
from custom_components.mycupra_connect.cariad.auth._eu_data_act import (
    _walk_fields,
    map_dataset_to_vehicle_data,
)
from custom_components.mycupra_connect.cariad.models import VehicleData
from custom_components.mycupra_connect.const import CONF_BRAND
from custom_components.mycupra_connect.coordinator import VagConnectCoordinator


_CC = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"


# ── 1:1 with the reference client ─────────────────────────────────────────────

# ── lifecycle around the login ────────────────────────────────────────────────

def _coord_self(reason: str = "", *, pending: bool = True) -> SimpleNamespace:
    portal = SimpleNamespace(last_login_interaction="", last_no_data_reason=reason)
    client = SimpleNamespace(_eu_portal=portal, _supplementary_eu_portal=None)
    entry = SimpleNamespace(entry_id="e1", data={CONF_BRAND: "skoda"})
    me = SimpleNamespace(
        _cariad_client=client, entry=entry, hass=MagicMock(),
        _portal_interaction_reason="",
        _data_act_session_expired_pending=pending,
        vehicles={},
    )
    # #1656 — the Repair now names the starved cars; borrow the real label
    # builder. With no vehicles it falls back to the brand, as before.
    me._no_data_vehicle_labels = (
        VagConnectCoordinator._no_data_vehicle_labels.__get__(me)
    )
    return me


def test_session_expired_repair_is_raised() -> None:
    me = SimpleNamespace(
        hass=MagicMock(), entry=SimpleNamespace(entry_id="e1", data={CONF_BRAND: "skoda"}),
    )
    with patch("homeassistant.helpers.issue_registry.async_create_issue") as create:
        VagConnectCoordinator._raise_data_act_session_expired_repair(me)
    create.assert_called_once()
    assert "data_act_session_expired_e1" in str(create.call_args.args)
    # No "remembered" assertion any more: #1867 removed the instance flag this
    # used to check, because it was the reason the repair could not be cleared
    # after a reload. See the inverted test at the end of this block.


def test_session_expired_repair_clears_once_data_flows_again() -> None:
    me = _coord_self("", pending=True)
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as delete, \
            patch("homeassistant.helpers.issue_registry.async_create_issue"):
        VagConnectCoordinator._update_data_act_no_data_repair(me)
    assert any("data_act_session_expired_e1" in str(c.args) for c in delete.call_args_list)


def test_session_expired_repair_survives_a_no_data_poll() -> None:
    # the kickoff can raise it mid-cycle; the same cycle's empty dataset must
    # not erase it straight away. This is the condition that carries meaning
    # and it is unchanged by #1867.
    me = _coord_self("empty", pending=True)
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as delete, \
            patch("homeassistant.helpers.issue_registry.async_create_issue"):
        VagConnectCoordinator._update_data_act_no_data_repair(me)
    assert not any("data_act_session_expired_e1" in str(c.args) for c in delete.call_args_list)


def test_a_repair_raised_before_a_reload_is_still_cleared() -> None:
    """Inverted on purpose, and this is the #1867 bug.

    The previous version of this test was called "is left alone when never
    raised" and asserted that a coordinator which had not itself raised the
    repair must not delete it. @Anoxym showed what that costs: the flag it
    keyed on lives on the coordinator instance, the repair lives in Home
    Assistant's issue registry, and a reload builds a new coordinator. So the
    repair outlived every object able to delete it and a user who had signed in
    again kept being told their session was expired.

    ``pending=False`` is exactly the state of a coordinator after a reload, so
    this is the old test with its expectation turned around.
    """
    me = _coord_self("", pending=False)
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as delete, \
            patch("homeassistant.helpers.issue_registry.async_create_issue"):
        VagConnectCoordinator._update_data_act_no_data_repair(me)
    assert any("data_act_session_expired_e1" in str(c.args) for c in delete.call_args_list)


def test_the_clear_needs_no_instance_memory_at_all() -> None:
    """A coordinator that has never heard of the flag must still clear it —
    an attribute that is simply absent is the real post-reload shape, not
    ``False``."""
    me = _coord_self("")
    del me._data_act_session_expired_pending
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as delete, \
            patch("homeassistant.helpers.issue_registry.async_create_issue"):
        VagConnectCoordinator._update_data_act_no_data_repair(me)
    assert any("data_act_session_expired_e1" in str(c.args) for c in delete.call_args_list)


def test_coordinator_source_carries_the_porsche_lifecycle_fixes() -> None:
    src = (_CC / "coordinator.py").read_text(encoding="utf-8")
    # M2 — every read failed auth → reauth instead of an endless interactive loop
    assert "every vehicle read failed authentication" in src
    # L1 — the solved-captcha hand-over is only promoted with a refresh token
    assert 'porsche_initial.get("refresh_token")' in src
    # L2 — and the hand-over key is stripped from entry.data afterwards
    assert 'k != "porsche_initial_tokens"' in src


# ── "everything is empty" made visible ────────────────────────────────────────

# ── Scout corrections ─────────────────────────────────────────────────────────

def _map(points: list[dict]) -> VehicleData:
    fields = _walk_fields({"data": points})
    return map_dataset_to_vehicle_data(fields, VehicleData(vin="X"))


def test_fuel_shaped_short_term_consumption_gets_its_own_field() -> None:
    d = _map([{"dataFieldName": "shortTermAverageConsumption",
               "value": "5.2 l/100km", "key": "k"}])
    assert d.short_term_avg_fuel_consumption_l_100km == 5.2
    assert d.short_term_avg_electric_consumption_kwh_100km is None


def test_electric_short_term_consumption_stays_electric() -> None:
    d = _map([{"dataFieldName": "shortTermAverageConsumption",
               "value": "15.8 kWh/100km", "key": "k"}])
    assert d.short_term_avg_electric_consumption_kwh_100km == 15.8
    assert d.short_term_avg_fuel_consumption_l_100km is None


@pytest.mark.parametrize("code", ["14", "15"])
def test_scr_status_codes_are_not_engine_start_counts(code: str) -> None:
    d = _map([{"dataFieldName": "scr_number_of_engine_starts", "value": code, "key": "k"}])
    assert d.engine_starts_count is None


def test_scr_count_range_is_still_a_count() -> None:
    d = _map([{"dataFieldName": "scr_number_of_engine_starts", "value": "13", "key": "k"}])
    assert d.engine_starts_count == 13


def test_charge_report_soc_lands_on_its_own_field_not_battery_soc() -> None:
    d = _map([{"dataFieldName": "battery_state_report.soc_at_charge_start",
               "value": "63", "key": "k"}])
    assert d.battery_soc_charge_report == 63
    assert d.battery_soc is None


def test_alarm_reason_is_mapped_verbatim() -> None:
    # #1396 (CUPRA Raval) — anti-theft alarm reason enum, kept as-is
    d = _map([{"dataFieldName": "dwa_alarm_reason",
               "value": "ALARM_REASON_DRIVERSDOOROPEN", "key": "k"}])
    assert d.alarm_reason == "ALARM_REASON_DRIVERSDOOROPEN"
    assert d.alarm_active is None  # a reason is not an "active now" flag


def test_blank_alarm_reason_is_not_a_value() -> None:
    d = _map([{"dataFieldName": "dwa_alarm_reason", "value": "  ", "key": "k"}])
    assert d.alarm_reason is None


def test_raval_der_envelope_packet_is_consumed_not_invented() -> None:
    # #1396 — bare ``data`` leaf = base64 DER envelope (two timestamps); it is
    # consumed as metadata so the Scout stops re-reporting it, no sensor.
    fields = _walk_fields({"data": [
        {"dataFieldName": "data",
         "value": "oRiCARGFAt6bmw8yMDI2MDkxMDIwMTMwNlqeDzIwMjYwOTEwMjAwMzA2WpwBAA==",
         "key": "k"},
    ]})
    d = map_dataset_to_vehicle_data(fields, VehicleData(vin="X"))
    assert d.alarm_reason is None
    # ``first()`` consumed it: no longer an unmapped (Scout-reported) field
    assert "data" not in d.raw_unmapped_fields


def test_unknown_leaf_still_surfaces_as_unmapped() -> None:
    # guard for the test above: an unrelated leaf DOES stay visible to the Scout
    fields = _walk_fields({"data": [
        {"dataFieldName": "some_new_leaf", "value": "1", "key": "k"},
    ]})
    d = map_dataset_to_vehicle_data(fields, VehicleData(vin="X"))
    assert "some_new_leaf" in d.raw_unmapped_fields


# ── position: freshest fix wins ───────────────────────────────────────────────

def test_freshest_position_beats_merge_order() -> None:
    older = VehicleData(vin="X", latitude=1.0, longitude=1.0, heading=10,
                        position_captured_at="2026-09-11T10:00:00Z")
    newer = VehicleData(vin="X", latitude=2.0, longitude=2.0, heading=20,
                        position_captured_at="2026-09-11T10:30:00Z")
    merged = merge_mod.merge_channels([("eu_data_act", older), ("brand_native", newer)])
    assert (merged.latitude, merged.longitude, merged.heading) == (2.0, 2.0, 20)
    assert merged.position_captured_at == "2026-09-11T10:30:00Z"
    assert merged.field_sources["latitude"] == "brand_native"
    assert merged.field_sources["heading"] == "brand_native"


def test_primary_keeps_position_when_it_is_the_freshest() -> None:
    newer = VehicleData(vin="X", latitude=1.0, longitude=1.0,
                        position_captured_at="2026-09-11T10:30:00Z")
    older = VehicleData(vin="X", latitude=2.0, longitude=2.0,
                        position_captured_at="2026-09-11T10:00:00Z")
    merged = merge_mod.merge_channels([("eu_data_act", newer), ("brand_native", older)])
    assert merged.latitude == 1.0
    assert merged.field_sources["latitude"] == "eu_data_act"


def test_untimestamped_pin_cannot_beat_a_timestamped_fix() -> None:
    no_ts = VehicleData(vin="X", latitude=1.0, longitude=1.0)
    with_ts = VehicleData(vin="X", latitude=2.0, longitude=2.0,
                          position_captured_at="2026-09-11T10:00:00Z")
    merged = merge_mod.merge_channels([("eu_data_act", no_ts), ("brand_native", with_ts)])
    assert merged.latitude == 2.0
    assert merged.field_sources["latitude"] == "brand_native"


def test_unparseable_timestamp_is_skipped_not_fatal() -> None:
    bad = VehicleData(vin="X", latitude=1.0, longitude=1.0, position_captured_at="yesterday")
    good = VehicleData(vin="X", latitude=2.0, longitude=2.0,
                       position_captured_at="2026-09-11T10:00:00Z")
    merged = merge_mod.merge_channels([("eu_data_act", bad), ("brand_native", good)])
    assert merged.latitude == 2.0


def test_single_channel_position_is_untouched() -> None:
    only = VehicleData(vin="X", latitude=1.0, longitude=1.0,
                       position_captured_at="2026-09-11T10:00:00Z")
    merged = merge_mod.merge_channels([("eu_data_act", only)])
    assert merged.latitude == 1.0
    assert merged.field_sources["latitude"] == "eu_data_act"


# ── entities + strings ────────────────────────────────────────────────────────

def test_sensor_source_gates_engine_starts_to_combustion_and_relaxes_trip_gate() -> None:
    src = (_CC / "sensor.py").read_text(encoding="utf-8")
    assert 'key="short_term_avg_fuel_consumption_l_100km"' in src
    assert 'key="battery_soc_charge_report"' in src
    # the trip-statistics capability gate only hides sensors WITHOUT a value
    assert "and vehicle.get(desc.data_key) is None" in src
    # engine starts on combustion cars only
    i = src.index('key="engine_starts_count"')
    assert 'condition="combustion"' in src[i:i + 900]


def test_binary_sensor_source_has_connect_contract_diagnostic() -> None:
    src = (_CC / "binary_sensor.py").read_text(encoding="utf-8")
    i = src.index('key="connect_contract_active"')
    assert "EntityCategory.DIAGNOSTIC" in src[i:i + 600]


# ── pre-push review fixes ─────────────────────────────────────────────────────

def test_coordinator_strips_the_token_handover_unconditionally() -> None:
    src = (_CC / "coordinator.py").read_text(encoding="utf-8")
    i = src.index('if "porsche_initial_tokens" in self.entry.data:')
    # the strip sits OUTSIDE the "promote only when the store is empty" block
    assert "porsche_initial.get(\"refresh_token\")" in src[:i]
    assert 'k != "porsche_initial_tokens"' in src[i:i + 400]
