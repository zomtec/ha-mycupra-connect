# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v4.7.8 — Porsche login 1:1 with the reference client (settle delay + plain
library User-Agent), the lifecycle fixes around it (dead refresh token → reauth,
solved-captcha hand-over hygiene, "session expired" repair that finally clears),
and the Scout/merge corrections shipped in the same release.
"""
from __future__ import annotations

from pathlib import Path


from custom_components.mycupra_connect.cariad import _channel_merge as merge_mod
from custom_components.mycupra_connect.cariad.models import VehicleData


_CC = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"


# ── 1:1 with the reference client ─────────────────────────────────────────────

# ── lifecycle around the login ────────────────────────────────────────────────

    # No "remembered" assertion any more: #1867 removed the instance flag this
    # used to check, because it was the reason the repair could not be cleared
    # after a reload. See the inverted test at the end of this block.


# ── "everything is empty" made visible ────────────────────────────────────────

# ── Scout corrections ─────────────────────────────────────────────────────────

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

def test_binary_sensor_source_has_connect_contract_diagnostic() -> None:
    src = (_CC / "binary_sensor.py").read_text(encoding="utf-8")
    i = src.index('key="connect_contract_active"')
    assert "EntityCategory.DIAGNOSTIC" in src[i:i + 600]


# ── pre-push review fixes ─────────────────────────────────────────────────────
