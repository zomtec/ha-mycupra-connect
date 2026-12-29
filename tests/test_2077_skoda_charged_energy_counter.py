# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2077 — the Škoda total charged energy is counted from the sessions.

The charging-statistics answer only covers the last 90 days, so a sum over it
is not a lifetime figure, and the total sensor (TOTAL_INCREASING, never allowed
to fall) would rise once and then stall. Instead each finished session is added
once, keyed by its session id, and the count is kept across polls and restarts.
The entries below have the live shape of the capture in the issue (display
strings with a no-break space, ``details.sessionId``, ``isActiveSession``).
"""
from __future__ import annotations


from custom_components.mycupra_connect.coordinator import _charge_ledger_snapshot

# ── the client and the restart ───────────────────────────────────────────────


def test_the_snapshot_never_breaks_the_vehicle_cache() -> None:
    class _NoLedger:
        pass

    class _Broken:
        def export_charge_ledger(self) -> dict:
            raise RuntimeError("boom")

    assert _charge_ledger_snapshot(None) == {}
    assert _charge_ledger_snapshot(_NoLedger()) == {}
    assert _charge_ledger_snapshot(_Broken()) == {}


# ── review findings ─────────────────────────────────────────────────────────
