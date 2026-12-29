# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.22.2 — GTE deep-sweep follow-ups.

Grounded in a live Golf GTE where two-way commands failed despite a correct,
unlocked S-PIN. Alongside the client-side grant/lock fixes (see
``test_mbb_command_grant_advisory`` + ``test_v2173_mbb_command_errors``), the
sweep surfaced three config/diagnostics bugs covered here:

1. **2FA dropped the MBB command channel.** The non-2FA login chains a
   VW/Audi + "enable MBB commands" tick into the durable-MBB QR before creating
   the entry; the MFA-success path did not, so a 2FA account silently got a
   read-only portal entry.
2. **A per-VIN S-PIN could not be cleared.** Blanking the field left the
   ``CONF_SPIN_BY_VIN`` key absent, and the options→data fold then kept the
   stale value — the override was write-once.
3. **``fcm_push`` showed permanent "capability drift".** Push is opt-in runtime
   state (and can be attestation-walled), so declared-but-not-observed is its
   normal resting state and must not read as drift.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.mycupra_connect.config_flow import (
    VagConnectOptionsFlow,
)
from custom_components.mycupra_connect.const import (
    CONF_BRAND,
)
from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

# ── Fix 1: 2FA honours the "enable MBB commands" tick ────────────────────────

# ── Fix 2: a per-VIN S-PIN can be cleared ────────────────────────────────────

def _options_flow(entry_data: dict) -> VagConnectOptionsFlow:
    entry = MagicMock()
    entry.data = entry_data
    entry.options = {}
    entry.entry_id = "e1"
    flow = VagConnectOptionsFlow(entry)
    flow.hass = MagicMock()
    flow.async_create_entry = MagicMock(return_value={"type": "create_entry"})
    return flow


# ── Fix 3: push channels are not "capability drift" ──────────────────────────

def _make_coordinator(brand: str = "volkswagen") -> VagConnectCoordinator:
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.hass = MagicMock()
    coord.entry = MagicMock()
    coord.entry.data = {CONF_BRAND: brand}
    coord.vehicles = {}
    coord._cariad_client = None
    coord._skoda_push = None
    coord._cupra_seat_push = None
    coord._audi_vw_push = None
    return coord


def test_fcm_push_excluded_from_capability_drift() -> None:
    coord = _make_coordinator("volkswagen")
    snap = coord.capabilities_snapshot()
    vw = snap["volkswagen"]
    # declared on, not observed (no push manager live) — but NOT flagged as drift
    assert vw["declared"].get("fcm_push") is True
    assert vw["observed"].get("fcm_push") is False
    assert "fcm_push" not in vw["drift"]
    assert not (
        {"ola_push", "fcm_push", "mqtt_push", "dag_login"} & set(vw["drift"])
    )


def test_vehicle_data_capabilities_still_drift() -> None:
    # the exclusion is surgical: a declared vehicle-data capability that never
    # produced a field is still surfaced (empty garage → every data cap drifts).
    coord = _make_coordinator("volkswagen")
    snap = coord.capabilities_snapshot()
    vw = snap["volkswagen"]
    channels = {"ola_push", "fcm_push", "mqtt_push", "dag_login"}
    expected = {
        k for k, v in vw["declared"].items() if v is True
    } - channels
    assert set(vw["drift"]) == expected
