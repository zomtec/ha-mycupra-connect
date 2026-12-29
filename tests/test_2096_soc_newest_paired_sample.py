# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2096 — the newer of two paired SoC samples wins, with its value and its time.

The ``battery_state_report.soc`` leaf under key 506cb83e has a time of its own:
the ``car_captured_time`` entry under key 72e1ae0b. The VALID HV pair and the
leaf are then two samples of one series, taken at different times. These tests
cover:

* the leaf pair, by key only (other points share the leaf's name, #1195);
* a paired time beats a borrowed one for the same name, whatever the times;
* the newer paired sample gives both value and time; on a tie, or when one
  side has no time of its own, the HV pair wins (#1088) with the HV time;
* ``reconcile`` refuses a sample older than the recorded one, except in the
  #1195 hold case, which the hold and its #2134 release decide;
* in the #1195 hold, a leaf with an own time newer than the held one gives
  that one sample, and the hold stays for the next poll; the hold keeps the
  held value when the time is borrowed, older, or unmarked.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

SOC_ISO = "2026-11-13T06:57:12+00:00"


LATER_ISO = "2026-11-13T12:00:00+00:00"


EARLIER_ISO = "2026-11-13T05:00:00+00:00"


# ── reconcile ────────────────────────────────────────────────────────────────
def _snap(
    soc: int, ts: str, *, own: bool | None = True, from_hv: bool = True,
    paired: bool | None = None,
) -> dict:
    out: dict = {
        "battery_soc": soc,
        "battery_soc_from_hv": from_hv,
        "field_captured_ts": {"battery_soc": ts},
        "field_source_leaf": {"battery_soc": "battery_state_report.soc"},
        "field_sources": {"battery_soc": "eu_data_act"},
    }
    if own is not None:
        out["field_captured_inherited"] = {"battery_soc": not own}
    # an own time from the key pair, unless the test says otherwise
    if own if paired is None else paired:
        out["battery_soc_ts_paired"] = True
    return out


def test_an_older_sample_does_not_replace_the_recorded_one() -> None:
    merged, notes = reconcile(_snap(31, LATER_ISO), _snap(32, SOC_ISO))
    assert merged["battery_soc"] == 31
    assert merged["field_captured_ts"]["battery_soc"] == LATER_ISO
    assert any("older sample" in n for n in notes)


def test_a_newer_sample_replaces_the_recorded_one() -> None:
    merged, _ = reconcile(_snap(32, SOC_ISO), _snap(31, LATER_ISO))
    assert merged["battery_soc"] == 31


def test_an_unmarked_snapshot_is_no_evidence() -> None:
    # a snapshot cached by an older version has no own-time mark
    merged, _ = reconcile(_snap(31, LATER_ISO, own=None), _snap(32, SOC_ISO))
    assert merged["battery_soc"] == 32


def test_a_borrowed_time_is_no_evidence() -> None:
    merged, _ = reconcile(_snap(31, LATER_ISO), _snap(32, SOC_ISO, own=False))
    assert merged["battery_soc"] == 32


def test_a_recorded_time_in_the_future_is_no_evidence() -> None:
    # a car clock that jumped ahead once must not block every later reading
    ahead = (datetime.now(tz=timezone.utc) + timedelta(days=2)).isoformat()
    merged, notes = reconcile(_snap(32, ahead), _snap(31, LATER_ISO))
    assert merged["battery_soc"] == 31
    assert merged["field_captured_ts"]["battery_soc"] == LATER_ISO
    assert not any("older sample" in n for n in notes)


def test_a_recorded_time_just_ahead_still_counts() -> None:
    # inside the margin: a small clock skew is still a real, newer sample
    soon = (datetime.now(tz=timezone.utc) + timedelta(minutes=2)).isoformat()
    merged, _ = reconcile(_snap(32, soon), _snap(31, LATER_ISO))
    assert merged["battery_soc"] == 32


def test_a_kept_sample_keeps_its_source_leaf() -> None:
    # the recorded value came from the leaf; an older HV sample does not
    # replace it, and the kept value keeps its own leaf name and HV flag
    prev = _snap(31, LATER_ISO, from_hv=False)
    fresh = _snap(32, SOC_ISO)
    fresh["field_source_leaf"] = {"battery_soc": "battery_level_HV.value"}
    merged, notes = reconcile(prev, fresh)
    assert merged["battery_soc"] == 31
    assert merged["field_source_leaf"]["battery_soc"] == "battery_state_report.soc"
    assert merged["battery_soc_from_hv"] is False
    assert any("older sample" in n for n in notes)


def test_a_refused_older_hv_delivery_does_not_start_the_hold() -> None:
    # after a #2134 release the recorded leaf 40 (12:00) has the flag False.
    # An older delivery with a VALID HV pair (45, 06:57) is refused, and it
    # must not set the flag: the next leaf-only 50 with a borrowed time is
    # shown, not held at 40 by the #1195 hold.
    prev = _snap(40, LATER_ISO, from_hv=False)
    merged1, notes = reconcile(prev, _snap(45, SOC_ISO))
    assert merged1["battery_soc"] == 40
    assert merged1["battery_soc_from_hv"] is False
    assert any("older sample" in n for n in notes)
    merged2, notes = reconcile(
        merged1, _snap(50, LATER_ISO, own=False, from_hv=False)
    )
    assert merged2["battery_soc"] == 50
    assert merged2["battery_soc_from_hv"] is False
    assert not any("held recorded" in n for n in notes)


def test_hold_releases_on_a_newer_own_leaf_time() -> None:
    merged, notes = reconcile(_snap(44, SOC_ISO), _snap(50, LATER_ISO, from_hv=False))
    assert merged["battery_soc"] == 50
    assert merged["field_captured_ts"]["battery_soc"] == LATER_ISO
    assert any("own capture time" in n for n in notes)


def test_hold_stays_on_an_older_own_leaf_time() -> None:
    merged, _ = reconcile(_snap(44, LATER_ISO), _snap(50, SOC_ISO, from_hv=False))
    assert merged["battery_soc"] == 44
    assert merged["field_captured_ts"]["battery_soc"] == LATER_ISO


def test_an_older_leaf_in_the_hold_case_still_releases_on_energy() -> None:
    # the recorded HV 80 (12:00) against a leaf-only poll with an older paired
    # time (06:57), a parked car and energy figures near 40 % that moved since
    # the recorded poll. This is the #1195 hold case, not an older delivery:
    # the #2134 energy release must stay reachable, as on main
    prev = _energy(_snap(80, LATER_ISO), 62.8, 78.5)
    fresh = _energy(_snap(40, SOC_ISO, from_hv=False), 31.4, 78.5)
    merged, notes = reconcile(prev, fresh)
    assert merged["battery_soc"] == 40
    assert any("hold released" in n for n in notes)
    assert not any("older sample" in n for n in notes)


def test_an_older_leaf_in_the_hold_case_is_held_without_evidence() -> None:
    # the same poll without energy figures: the hold keeps the recorded 80
    # with its own time, and the refusal of an older delivery does not run
    merged, notes = reconcile(_snap(80, LATER_ISO), _snap(40, SOC_ISO, from_hv=False))
    assert merged["battery_soc"] == 80
    assert merged["field_captured_ts"]["battery_soc"] == LATER_ISO
    assert merged["battery_soc_from_hv"] is True
    assert not any("older sample" in n for n in notes)


def test_a_frozen_older_leaf_in_the_hold_case_meets_the_energy_check() -> None:
    # the recorded HV 80 (12:00) against a leaf-only poll that repeats 80
    # with an older paired time (06:57). The energy figures moved to 40 %
    # on a parked car. The hold keeps 80, and the energy check corrects
    # it, as on main; the older-sample refusal does not run
    prev = _energy(_snap(80, LATER_ISO), 80.0, 100.0)
    fresh = _energy(_snap(80, SOC_ISO, from_hv=False), 40.0, 100.0)
    merged, notes = reconcile(prev, fresh)
    assert merged["battery_soc"] == 40
    assert any("energy-derived" in n for n in notes)
    assert not any("older sample" in n for n in notes)
    assert "battery_soc_ts_paired" not in merged


def test_hold_stays_on_a_borrowed_leaf_time() -> None:
    merged, _ = reconcile(
        _snap(44, SOC_ISO), _snap(50, LATER_ISO, own=False, from_hv=False)
    )
    assert merged["battery_soc"] == 44


def test_energy_veto_still_blocks_the_release() -> None:
    fresh = _snap(74, LATER_ISO, from_hv=False)
    fresh["battery_available_kwh"] = 290.0  # 55.4 % of 523: agrees with the held 55
    fresh["battery_cap_kwh"] = 523.0
    merged, _ = reconcile(_snap(55, SOC_ISO), fresh)
    assert merged["battery_soc"] == 55


def _energy(snap: dict, avail: float, cap: float = 100.0) -> dict:
    return {**snap, "battery_available_kwh": avail, "battery_cap_kwh": cap}


def test_a_kept_sample_stands_against_the_older_energy() -> None:
    # the recorded value is kept because this delivery is an older snapshot;
    # its energy figures are from that older delivery too, so the guard must
    # not replace the newer value with them, HV car or not
    for from_hv in (True, False):
        prev = _energy(_snap(80, LATER_ISO, from_hv=from_hv), 62.8, 78.5)
        fresh = _energy(_snap(40, SOC_ISO, from_hv=from_hv), 31.4, 78.5)
        merged, notes = reconcile(prev, fresh)
        assert any("older sample" in n for n in notes)
        assert merged["battery_soc"] == 80
        assert merged["battery_soc_ts_paired"] is True


def test_an_imported_value_keeps_its_own_time_mark() -> None:
    # False (an own time) is carried like True (a borrowed one)
    prev = {"odometer_km": 999, "field_imported_from_export": ["odometer_km"],
            "field_sources": {"odometer_km": "eu_data_act"},
            "field_captured_ts": {"odometer_km": LATER_ISO},
            "field_captured_inherited": {"odometer_km": False}}
    merged, _ = reconcile(prev, {"odometer_km": None})
    assert merged["odometer_km"] == 999
    assert merged["field_captured_inherited"] == {"odometer_km": False}


def test_a_hold_of_a_leaf_value_is_not_contested_again() -> None:
    # the held value came from the leaf; this poll's contested twins are not
    # about it and must not move it
    prev = _snap(31, LATER_ISO)  # a leaf value on a car that sends the pair
    fresh = _snap(67, SOC_ISO, own=False, from_hv=False)
    fresh["contested_fields"] = {"battery_state_report.soc": ["30", "67"]}
    merged, _ = reconcile(prev, fresh)
    assert merged["battery_soc"] == 31


def test_an_older_sample_with_contested_twins_keeps_the_recorded_one() -> None:
    # the older poll's twins are both older than the recorded 31: the twin
    # closest to 31 must not take its place
    fresh = _snap(70, EARLIER_ISO, from_hv=False)
    fresh["contested_fields"] = {"battery_state_report.soc": ["30", "70"]}
    fresh["ambiguous_fields"] = {"battery_soc": "2 candidates disagree: 30 vs 70"}
    merged, notes = reconcile(_snap(31, LATER_ISO, from_hv=False), fresh)
    assert merged["battery_soc"] == 31
    assert "battery_soc" not in merged.get("ambiguous_fields", {})
    assert any("older sample" in n for n in notes)


def test_a_kept_sample_keeps_its_own_ambiguity_note() -> None:
    # #2252: the kept value gets back what describes it, not the rejected
    # sample's note
    prev = _snap(31, LATER_ISO, from_hv=False)
    prev["ambiguous_fields"] = {"battery_soc": "2 candidates disagree: 31 vs 76"}
    fresh = _snap(70, EARLIER_ISO, from_hv=False)
    fresh["ambiguous_fields"] = {"battery_soc": "2 candidates disagree: 30 vs 70"}
    merged, notes = reconcile(prev, fresh)
    assert any("older sample" in n for n in notes)
    assert merged["battery_soc"] == 31
    assert merged["ambiguous_fields"] == prev["ambiguous_fields"]


def test_a_leaf_released_on_its_own_time_stands_against_the_energy() -> None:
    # held 40 (06:57), the leaf 74 with a newer own time (12:00), energy 58 %:
    # neither the veto nor the energy release applies, the own time releases,
    # and the energy guard must not then put 58 next to the leaf's time
    fresh = _energy(_snap(74, LATER_ISO, from_hv=False), 58.0)
    merged, notes = reconcile(_snap(40, SOC_ISO), fresh)
    assert any("own capture time" in n for n in notes)
    assert merged["battery_soc"] == 74
    assert merged["field_captured_ts"]["battery_soc"] == LATER_ISO


def test_an_own_stamp_without_the_pair_is_no_evidence_in_reconcile() -> None:
    # a frozen leaf with a sibling stamp of its own, newer than the held HV
    # value (#1195): no release, and an HV sample is not refused against it
    frozen = _snap(67, LATER_ISO, from_hv=False, paired=False)
    merged, notes = reconcile(_snap(55, SOC_ISO), frozen)
    assert merged["battery_soc"] == 55
    assert not any("hold released" in n for n in notes)
    merged, notes = reconcile(frozen, _snap(55, SOC_ISO))
    assert merged["battery_soc"] == 55
    assert not any("older sample" in n for n in notes)


def test_the_age_release_ends_the_hold_also_with_a_newer_own_time() -> None:
    # the HV pair stopped days ago: the 24 h + odometer evidence ends the hold
    # for good, even when the newer own leaf time would release this sample
    prev = _snap(55, "2026-11-08T10:00:00+00:00")
    fresh = _snap(74, "2026-11-16T10:00:00+00:00", from_hv=False)
    fresh["field_captured_ts"]["odometer_km"] = "2026-11-16T09:00:00+00:00"
    merged, notes = reconcile(prev, fresh)
    assert merged["battery_soc"] == 74
    assert any("h older than the leaf" in n for n in notes)
    assert merged["battery_soc_from_hv"] is False


def test_a_derived_soc_loses_the_paired_mark() -> None:
    # never-HV car: the paired leaf 94, energy 67 %: the guard writes 67, and
    # 67 is no dated sample
    fresh = _energy(_snap(94, LATER_ISO, from_hv=False), 67.0)
    merged, notes = reconcile(_snap(90, SOC_ISO, from_hv=False), fresh)
    assert merged["battery_soc"] == 67
    assert "battery_soc_ts_paired" not in merged


def test_a_paired_leaf_is_not_contested_by_another_soc_name() -> None:
    # a car without the HV pair: the paired leaf 31 wins; the "soc" twins'
    # contest must not put another value next to its paired time
    prev = _snap(40, SOC_ISO, from_hv=False)
    fresh = _snap(31, LATER_ISO, from_hv=False)
    fresh["contested_fields"] = {"soc": ["38", "76"]}
    merged, _ = reconcile(prev, fresh)
    assert merged["battery_soc"] == 31
    assert merged["battery_soc_ts_paired"] is True
