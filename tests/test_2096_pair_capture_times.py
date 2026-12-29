# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2096 — the state of charge and the odometer show their OWN capture time.

A flat EU Data Act export is an unordered event log. The walker gave every
value the time of the nearest capture entry before it in the list, so when the
portal reordered the list between two downloads the same, unchanged reading
got a different ``data_captured_at`` (up to 2.5 h off on one ID.7).

Two values can be tied to their time by KEY instead of by position: each of
``battery_level_HV.value`` / ``.state`` and ``mileage.value`` / ``.state`` has
a ``timestamp`` entry under a fixed key that is present in exactly the same
exports. Where that key carries ONE time in the file, the value takes it as its
own stamp. Everything else stays exactly as it was before:

* every stamp that was recorded before is recorded again, inherited ones
  included, so the consumers of ``field_captured_ts`` (the #2134 hold release,
  the stale-feed verdict, #465/#529 conflict choice, the ``last_seen`` cap)
  behave as before for every export without a unique pair; the control in these
  tests is the same walk with the pairing switched off;
* only the DISPLAY changes: ``data_captured_at`` for the state of charge and the
  odometer is shown when the stamp is the value's own, not when it was borrowed
  from a neighbouring capture entry. That is carried by
  ``field_captured_inherited``.
"""
from __future__ import annotations




NEW_MAP = "field_captured_inherited"


# ── the map travels and is dropped with field_captured_ts ────────────────────
def test_the_map_is_listed_with_the_provenance_maps() -> None:
    from custom_components.mycupra_connect.cariad.vehicle_cache import _PROVENANCE_MAPS
    from custom_components.mycupra_connect.coordinator import (
        _PROVENANCE_MAPS as COORD_MAPS,
    )

    assert NEW_MAP in _PROVENANCE_MAPS
    assert NEW_MAP in COORD_MAPS


def test_strip_held_drops_the_flag_with_the_stamp() -> None:
    from custom_components.mycupra_connect.cariad import _channel_merge as cm
    from custom_components.mycupra_connect.cariad.vehicle_cache import strip_held

    owner = sorted(cm._HELD_PUSH_SOURCES)[0]
    snap = {
        "battery_soc": 55,
        "field_sources": {"battery_soc": owner},
        "field_captured_ts": {"battery_soc": "2026-11-08T10:00:00+00:00"},
        "field_captured_inherited": {"battery_soc": True, "odometer_km": True},
    }
    out = strip_held(snap)
    assert out["field_captured_inherited"] == {"odometer_km": True}
    assert snap["field_captured_inherited"] == {"battery_soc": True, "odometer_km": True}


def test_a_held_soc_keeps_its_own_flag_not_the_fresh_leafs() -> None:
    from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile
    from tests.test_2134_hv_hold_release import _fresh, _prev

    held = _prev()  # held 55, stamp recorded as its own
    fresh = _fresh(67, avail=55.5, cap=100.0)
    fresh["field_captured_inherited"] = {"battery_soc": True}
    merged, _ = reconcile(held, fresh)
    assert merged["battery_soc"] == 55
    assert "battery_soc" not in merged["field_captured_inherited"]
    # and the reverse: the held value was recorded as inherited
    held2 = _prev()
    held2["field_captured_inherited"] = {"battery_soc": True}
    fresh2 = _fresh(67, avail=55.5, cap=100.0)
    merged2, _ = reconcile(held2, fresh2)
    assert merged2["field_captured_inherited"]["battery_soc"] is True


def test_a_carried_soc_keeps_its_flag() -> None:
    from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile
    from tests.test_2134_hv_hold_release import _prev

    prev = _prev()
    prev["field_captured_inherited"] = {"battery_soc": True}
    merged, _ = reconcile(prev, {"battery_soc": None, "battery_soc_from_hv": None,
                                 "field_captured_ts": {}})
    assert merged["battery_soc"] == 55
    assert merged["field_captured_inherited"]["battery_soc"] is True


def test_the_imported_value_carried_across_polls_keeps_its_flag() -> None:
    from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

    prev = {"odometer_km": 999, "field_imported_from_export": ["odometer_km"],
            "field_sources": {"odometer_km": "eu_data_act"},
            "field_captured_ts": {"odometer_km": "2026-11-08T10:00:00+00:00"},
            "field_captured_inherited": {"odometer_km": True}}
    merged, _ = reconcile(prev, {"odometer_km": None})
    assert merged["odometer_km"] == 999
    assert merged["field_captured_inherited"] == {"odometer_km": True}
