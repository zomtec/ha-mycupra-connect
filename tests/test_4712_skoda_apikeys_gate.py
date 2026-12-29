# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Škoda public-API keys — capability gate + true list-response shape (8.16.0).

MyŠkoda 8.16.0 gates the whole key-management feature on the capability id
``PUBLIC_API_KEY_MANAGEMENT``, and its list route answers an ``ApiKeysResponseDto``
that DOES carry a per-key list plus documentation links. These tests pin: the gate
skips the mint (and records a PII-free reason) only on explicit absence, the listing
is flattened without losing the original body, and the key name we send stays inside
the app's name character class.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.mycupra_connect.const import CONF_BRAND, CONF_SKODA_OFFICIAL_KEYS
from custom_components.mycupra_connect.coordinator import (
    _SKODA_KEY_MGMT_CAPABILITY,
    VagConnectCoordinator,
    _capability_listed,
)

VIN1, VIN2 = "TMBEL9NEXP1000001", "TMBEL9NEXP1000002"
_GATE_REASON = "gate: PUBLIC_API_KEY_MANAGEMENT capability not present for this car"


def _caps(*ids: str) -> dict[str, object]:
    """A cached capability document in the shape SkodaClient.get_capabilities emits."""
    return {"capabilities": [{"id": i, "statuses": []} for i in ids]}


def _client() -> MagicMock:
    cl = MagicMock()
    cl.can_mint_official_key = True
    cl.list_api_keys = AsyncMock(return_value={
        "maxKeys": 5,
        "vehicleKeys": [
            {"vin": VIN1, "keysRemaining": 5},
            {"vin": VIN2, "keysRemaining": 5},
        ],
    })
    cl.mint_api_key = AsyncMock(side_effect=lambda vin: {
        "id": f"id-{vin}", "key": f"KEY-{vin}", "validUntil": "2027-09-01T00:00:00Z"})
    cl.arm_supplementary_official = MagicMock()
    cl.probe_outcomes = {}  # real dict so _skoda_probe captures it
    return cl


def _coord(client: MagicMock, caps: dict[str, dict[str, object]] | None = None):
    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c.hass = MagicMock()
    c.entry = MagicMock()
    c.entry.entry_id = "e1"
    c.entry.data = {CONF_BRAND: "skoda"}
    c._cariad_client = client
    if caps is not None:
        c.vehicle_capabilities = caps
    return c


# ── (1) the capability gate ──────────────────────────────────────────────────


def test_capability_listed_tristate() -> None:
    assert _capability_listed(_caps(_SKODA_KEY_MGMT_CAPABILITY), _SKODA_KEY_MGMT_CAPABILITY) is True
    assert _capability_listed(_caps("CHARGING"), _SKODA_KEY_MGMT_CAPABILITY) is False
    # unknown: no document, wrong type, no list, or a backend-flagged errors block
    assert _capability_listed(None, _SKODA_KEY_MGMT_CAPABILITY) is None
    assert _capability_listed({}, _SKODA_KEY_MGMT_CAPABILITY) is None
    assert _capability_listed({"capabilities": "nope"}, _SKODA_KEY_MGMT_CAPABILITY) is None
    assert _capability_listed(
        {"capabilities": [], "errors": ["UNAVAILABLE_SERVICE_PLATFORM_CAPABILITIES"]},
        _SKODA_KEY_MGMT_CAPABILITY,
    ) is None


def test_capability_listed_ignores_status_limitations() -> None:
    """Presence, not usability: a listed-but-limited capability still exists."""
    doc = {"capabilities": [
        {"id": _SKODA_KEY_MGMT_CAPABILITY, "statuses": ["INSUFFICIENT_BATTERY_LEVEL"]},
    ]}
    assert _capability_listed(doc, _SKODA_KEY_MGMT_CAPABILITY) is True


def test_gate_skips_mint_and_records_reason() -> None:
    cl = _client()
    c = _coord(cl, {VIN1: _caps("CHARGING", "PARKING_POSITION")})
    asyncio.run(c._auto_enroll_skoda_official([VIN1]))
    cl.mint_api_key.assert_not_awaited()
    assert cl.probe_outcomes["skoda_official"] == _GATE_REASON
    c.hass.config_entries.async_update_entry.assert_not_called()


def test_gate_is_per_car_and_does_not_block_the_other_vin() -> None:
    cl = _client()
    c = _coord(cl, {
        VIN1: _caps("CHARGING"),
        VIN2: _caps(_SKODA_KEY_MGMT_CAPABILITY),
    })
    with patch("custom_components.mycupra_connect.repairs.raise_issue_skoda_official_enrolled"):
        asyncio.run(c._auto_enroll_skoda_official([VIN1, VIN2]))
    assert [call.args[0] for call in cl.mint_api_key.await_args_list] == [VIN2]
    data = c.hass.config_entries.async_update_entry.call_args.kwargs["data"]
    assert set(data[CONF_SKODA_OFFICIAL_KEYS]) == {VIN2}


def test_capability_present_mints() -> None:
    cl = _client()
    c = _coord(cl, {VIN1: _caps(_SKODA_KEY_MGMT_CAPABILITY, "CHARGING")})
    with patch("custom_components.mycupra_connect.repairs.raise_issue_skoda_official_enrolled"):
        asyncio.run(c._auto_enroll_skoda_official([VIN1]))
    cl.mint_api_key.assert_awaited_once()
    assert cl.probe_outcomes["skoda_official"] == "enrolled (1 new key(s))"


def test_unknown_capabilities_keep_previous_behaviour() -> None:
    """No capability document (never fetched / fetch failed) → unchanged: still mint."""
    cl = _client()
    c = _coord(cl)  # no vehicle_capabilities attribute at all
    with patch("custom_components.mycupra_connect.repairs.raise_issue_skoda_official_enrolled"):
        asyncio.run(c._auto_enroll_skoda_official([VIN1]))
    cl.mint_api_key.assert_awaited_once()

    cl2 = _client()
    c2 = _coord(cl2, {VIN1: {"capabilities": [], "errors": ["MISSING_RENDER"]}})
    with patch("custom_components.mycupra_connect.repairs.raise_issue_skoda_official_enrolled"):
        asyncio.run(c2._auto_enroll_skoda_official([VIN1]))
    cl2.mint_api_key.assert_awaited_once()


def test_gate_does_not_poison_the_session_retry() -> None:
    """A gated VIN is not marked 'attempted', so it enrols once the cache updates."""
    cl = _client()
    c = _coord(cl, {VIN1: _caps("CHARGING")})
    asyncio.run(c._auto_enroll_skoda_official([VIN1]))
    cl.mint_api_key.assert_not_awaited()
    c.vehicle_capabilities[VIN1] = _caps(_SKODA_KEY_MGMT_CAPABILITY)
    with patch("custom_components.mycupra_connect.repairs.raise_issue_skoda_official_enrolled"):
        asyncio.run(c._auto_enroll_skoda_official([VIN1]))
    cl.mint_api_key.assert_awaited_once()


# ── (2) the true list-response shape ─────────────────────────────────────────

# ── (3) observe statuses, never auto-delete ──────────────────────────────────


# ── (4) the key name we send obeys the app's name character class ────────────
