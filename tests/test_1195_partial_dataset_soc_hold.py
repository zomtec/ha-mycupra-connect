# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1195 — a partial poll that drops the HV pair must not publish the frozen leaf.

The EU Data Act portal ships the SoC two ways: the single-occurrence, VALID
``battery_level_HV`` pair (the reliable live value) and a ``battery_state_report.soc``
leaf that can be the frozen value from the last stop-charging report, stamped with
a fresh-looking capture time. When a poll OMITS the HV pair, only that frozen leaf
survives — and on a car that normally reports HV the integration would publish it
as a phantom SoC up/down while the car is parked. ``reconcile`` now holds the
recorded value in that case.

The fixtures are soulriding's real CUPRA Born datasets 12–15 (#1195), redacted to
``<REDACTED>`` VIN/user_id. Chronologically: 12 has the live HV pair (SoC 66),
13 and 14 are partial (HV absent, only the frozen leaf 67), 15 has the HV pair
again (SoC 55). A correct parser+reconcile reads 66 → 66 → 66 → 55, never 67.
"""
from __future__ import annotations


from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

# ── the reconcile guard in isolation ──────────────────────────────────────────
def test_leaf_only_after_hv_holds_recorded() -> None:
    prev = {"battery_soc": 55, "battery_soc_from_hv": True}
    fresh = {"battery_soc": 67, "battery_soc_from_hv": False}
    merged, notes = reconcile(prev, fresh)
    assert merged["battery_soc"] == 55
    assert merged["battery_soc_from_hv"] is True  # provenance stays HV (sticky)
    assert any("held recorded 55" in n for n in notes)


def test_never_hv_car_keeps_trusting_the_leaf() -> None:
    # A car that never ships HV: provenance is never True, so the guard is inert
    # and the leaf value is trusted — no regression.
    prev = {"battery_soc": 67, "battery_soc_from_hv": False}
    fresh = {"battery_soc": 70, "battery_soc_from_hv": False}
    merged, _ = reconcile(prev, fresh)
    assert merged["battery_soc"] == 70


def test_a_real_hv_poll_updates_normally() -> None:
    prev = {"battery_soc": 55, "battery_soc_from_hv": True}
    fresh = {"battery_soc": 60, "battery_soc_from_hv": True}
    merged, _ = reconcile(prev, fresh)
    assert merged["battery_soc"] == 60


def test_provenance_survives_a_soc_less_poll() -> None:
    # A poll with no SoC at all carries the recorded one forward AND keeps the HV
    # provenance sticky, so the next leaf-only poll is still guarded.
    prev = {"battery_soc": 55, "battery_soc_from_hv": True}
    fresh = {"battery_soc": None, "battery_soc_from_hv": None}
    merged, _ = reconcile(prev, fresh)
    assert merged["battery_soc"] == 55
    assert merged["battery_soc_from_hv"] is True


# ── #1231 — cross-channel: a LIVE channel's SoC must not be held ───────────────
def test_1231_live_channel_soc_is_not_held_over_eu_da_leaf() -> None:
    # Ra72xx: vw.de PRIMARY + EU Data Act supplementary. The channel merge hands
    # battery_soc to the live website_authproxy channel (live-supersede) while
    # battery_soc_from_hv stays owned by the eu_data_act batch feed (leaf → False).
    # The #1195 leaf-only hold must NOT fire — the live 54 stands, not recorded 55,
    # so SoC no longer "bounces to 55" / lags the live vw.de channel.
    prev = {"battery_soc": 55, "battery_soc_from_hv": True}
    fresh = {
        "battery_soc": 54,
        "battery_soc_from_hv": False,
        "field_sources": {
            "battery_soc": "website_authproxy",
            "battery_soc_from_hv": "eu_data_act",
        },
    }
    merged, notes = reconcile(prev, fresh)
    assert merged["battery_soc"] == 54  # live vw.de value kept
    assert not any("held recorded" in n for n in notes)


def test_1231_single_channel_eu_da_leaf_still_holds() -> None:
    # No regression to #1195: a pure EU-DA car names battery_soc's source
    # 'eu_data_act', so a leaf-only poll after an HV poll is still held.
    prev = {"battery_soc": 55, "battery_soc_from_hv": True}
    fresh = {
        "battery_soc": 67,
        "battery_soc_from_hv": False,
        "field_sources": {"battery_soc": "eu_data_act"},
    }
    merged, _ = reconcile(prev, fresh)
    assert merged["battery_soc"] == 55  # held — #1195 intact
