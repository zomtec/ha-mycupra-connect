# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1310 (indigomejor) — two grounded fixes from his debug captures.

1. The Škoda ``primaryEngineRange.currentSoCInPercent`` was mapped to a 12V SoC
   sensor on an unverified #116 scout note. His raw payloads show the backend
   mirrors the fuel level into that field on a combustion engine (100/100 full,
   41/41 part-tank, fuel gauge matching), so a "SoC" equal to the fuel level is
   the fuel duplicated, not a 12V reading — it must not surface as one.
2. Škoda fills the per-trip (last_trip_*) keys from its own mysmob parse, so it
   belongs in the sensor-spawn brand gate. It does NOT fill the lifetime_*
   aggregates (its mysmob endpoint returns a weekly window, not a lifetime total —
   corrected in a later #1310 pass). The CARIAD-BFF FETCH gate stays audi/volkswagen
   only (Škoda has the per-trip data inline), so no wrong trip-stats call fires.
"""
from __future__ import annotations




# ── 1. 12V-vs-fuel mirror guard ─────────────────────────────────────────────

# ── 2. Trip-stats brand gates (spawn includes Škoda; fetch does not) ─────────

def test_skoda_in_sensor_spawn_gate() -> None:
    from custom_components.mycupra_connect.sensor import _TRIP_STATS_BRANDS
    assert "skoda" in _TRIP_STATS_BRANDS
    assert {"audi", "volkswagen"} <= _TRIP_STATS_BRANDS


def test_spawn_gate_covers_trip_stat_keys() -> None:
    # last_trip_* (Škoda + Audi/VW) and lifetime_* (Audi/VW only) must all be in
    # the spawn key-set. Škoda leaves lifetime_* None → hide-empty → no sensor, but
    # the keys stay so Audi/VW's lifetime aggregates still spawn.
    from custom_components.mycupra_connect.sensor import _TRIP_STATS_KEYS
    assert {
        "last_trip_distance_km",
        "last_trip_avg_speed_kmh",
    } <= _TRIP_STATS_KEYS
    assert {
        "lifetime_distance_km",
        "lifetime_avg_fuel_consumption_l_100km",
        "lifetime_avg_electric_consumption_kwh_100km",
    } <= _TRIP_STATS_KEYS


def test_skoda_not_in_coordinator_fetch_gate() -> None:
    # the CARIAD-BFF /tripstatistics fetch must NOT fire for Škoda (its trip data
    # comes from the mysmob parse), so the fetch gate stays audi/volkswagen only.
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
    assert "skoda" not in VagConnectCoordinator._TRIP_STATS_BRANDS
    assert set(VagConnectCoordinator._TRIP_STATS_BRANDS) == {"audi", "volkswagen"}


# ── follow-up fixes from indigomejor's v4.6.0b1 field test (comment 5507008727) ──

def test_suppressed_12v_soc_is_not_carried_forward() -> None:
    # #1310 — _primary_soc_or_none suppresses the fuel-mirror by returning None;
    # carrying primary_engine_soc_pct forward resurrected the stale full-tank value
    # and latched the bogus 12V sensor at 100 % forever. It must NOT be carried.
    from custom_components.mycupra_connect.cariad.vehicle_cache import (
        CARRY_FORWARD_FIELDS,
        reconcile,
    )
    assert "primary_engine_soc_pct" not in CARRY_FORWARD_FIELDS
    merged, _ = reconcile({"primary_engine_soc_pct": 100},
                          {"primary_engine_soc_pct": None})
    assert merged["primary_engine_soc_pct"] is None  # suppression sticks


def test_diagnostics_scrub_masks_vin_inside_a_url_under_an_unlisted_key() -> None:
    # #1310 — a render URL embeds the full VIN in the blob filename; the
    # string-value scrub masked only email + GPS, so the VIN leaked. The string
    # branch masks it now, and leaves the rest of the string alone.
    #
    # #1832 moved this off ``render_url``. That key is in _REDACT_KEYS now, so
    # the key match wins before the string branch is reached — asserting #1310's
    # guarantee there would have stayed green while measuring nothing. The
    # guarantee itself is unchanged and still worth pinning, so it is measured
    # here under a key neither set lists, which is where the string branch is
    # genuinely the thing doing the work. The key-level behaviour that replaced
    # it is asserted in tests/test_1832_render_url_spellings.py.
    #
    # The VIN is visibly invented (zeroed serial) and still 17 characters, which
    # is all the masking assertion needs.
    import json

    from custom_components.mycupra_connect.diagnostics import _scrub
    out = _scrub({
        "some_unlisted_key": (
            "https://x.blob.core.windows.net/widget-renders/"
            "TMBJK0NX4MY000000.png?etag=0x8DEEC19E6798565"
        ),
    }, gps_round=False)
    blob = json.dumps(out)
    assert "TMBJK0NX4MY000000" not in blob      # full VIN gone
    # The masked tail survives. Asserted as the whole mask rather than the bare
    # six characters: the placeholder VIN ends in a zero run, so a bare-digits
    # check would also pass against text that never went through the masker.
    assert "***000000" in blob
    assert "0x8DEEC19E6798565" in blob           # etag hash untouched
