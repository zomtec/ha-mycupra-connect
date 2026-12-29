# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.24.0 — triaged sweep fixes (each root-caused against a live report).

- #915 (VW Canada, vrouleau + amateurdeveloper): a 5xx from the NA
  signin-service is VW's outage, not a wrong password. It must NOT surface as
  AuthenticationError (which fires an unwinnable reauth prompt); a 401 still
  must.
- #912 (Audi A6 e-tron PPE, Mirjam9): the start_climate_control SERVICE now
  applies the same force_ppe_climate gate the basic start already had.
- #931 (Golf GTE, SparkyDan555): actual_charge_rate is a deci portal field, and
  a miles-per-hour rate is converted so the km/h sensor is truthful.
- #909 (Audi e-tron GT, Lagaff86): a gateway-denied MBB operationList is
  negative-cached instead of being re-requested every poll.
- #933 (same reporter): a 429 — including our own client-side cooldown — is a
  self-healing poll error, not a backend failure worth escalating.
- #923 (VW T-Roc, fight3): an empty parkingposition response keeps the last
  known position instead of blanking it.
"""
from __future__ import annotations




# ── #915: signin-service 5xx is an outage, not bad credentials ───────────────

# ── #912: the climate SERVICE honours force_ppe_climate ─────────────────────

# ── #931: charge-rate scaling + unit honesty ────────────────────────────────

# ── #909: MBB operationList negative cache ──────────────────────────────────

# ── #933: our own rate-limit cooldown is self-healing ───────────────────────

# ── #923: an empty parkingposition keeps the last known position ────────────

def test_923_previous_position_carried_over_empty_poll() -> None:
    from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

    previous = {"latitude": 48.1, "longitude": 11.5}
    merged, _notes = reconcile(previous, {"latitude": None, "longitude": None})
    assert merged["latitude"] == 48.1
    assert merged["longitude"] == 11.5


def test_923_fresh_position_still_wins() -> None:
    from custom_components.mycupra_connect.cariad.vehicle_cache import reconcile

    previous = {"latitude": 48.1, "longitude": 11.5}
    merged, _notes = reconcile(previous, {"latitude": 52.5, "longitude": 13.4})
    assert merged["latitude"] == 52.5
    assert merged["longitude"] == 13.4
