# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#465 (toglo, VW Tayron PHEV) — kill the self-sustaining vw.de refresh loop.

The coordinator persists rotated vw.de/MBB cookies+tokens back into the entry on
nearly every poll. ``_async_update_listener`` treated each of those writes as a
user settings change and called ``async_request_refresh``, which triggered the
next persist -> a self-sustaining ~10-16 s loop that hammered identity.vwgroup.io
and flip-flopped the per-source (Datenquelle) sensors. Four surgical fixes:

1. every coordinator-owned entry write goes through ``_self_update_entry``, which
   records a fingerprint the listener uses to skip its own writes (a genuine
   options save still soft-applies/reloads);
2. one silent-resume GET per poll cycle — a proactive roll that already found the
   SSO dead makes the reactive refresh re-use the verdict instead of a 2nd GET;
3. the manual/command refresh path recomputes ``channel_status`` like the poll
   loop, so the source sensors don't flip between manual and scheduled polls;
4. when the supplementary contributes nothing, provenance falls back to the
   primary channel name instead of going None.
"""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock


from custom_components.mycupra_connect.const import (
    CONF_BRAND,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)


# ── (1) listener: skip our own writes, honour genuine options saves ──────────

def _run_listener(entry, coord):
    from custom_components.mycupra_connect import _async_update_listener

    entry.runtime_data = coord
    hass = MagicMock()
    hass.config_entries.async_reload = AsyncMock()
    asyncio.run(_async_update_listener(hass, entry))
    return hass


def _coord_stub():
    # Minimal listener-facing coordinator: only the attrs the listener touches.
    return SimpleNamespace(
        async_request_refresh=AsyncMock(),
        _self_entry_write_fp=None,
    )


def test_listener_skips_refresh_on_a_coordinator_self_write() -> None:
    """A persistence write whose fingerprint the coordinator recorded is NOT a
    settings change: no reload, no soft-update write, no refresh."""
    from custom_components.mycupra_connect.coordinator import entry_settings_fingerprint

    data = {
        CONF_BRAND: "volkswagen", CONF_USERNAME: "u", CONF_PASSWORD: "p",
        "supplementary_authproxy_cookies": [{"name": "sso", "value": "rotated"}],
    }
    entry = SimpleNamespace(entry_id="e1", data=data, options={})
    coord = _coord_stub()
    # The coordinator stamped this exact resulting state before it wrote.
    coord._self_entry_write_fp = entry_settings_fingerprint(data, {})

    hass = _run_listener(entry, coord)

    coord.async_request_refresh.assert_not_awaited()
    hass.config_entries.async_reload.assert_not_called()
    hass.config_entries.async_update_entry.assert_not_called()


def test_listener_refreshes_on_a_genuine_options_change() -> None:
    """A real options save (scan interval) has a different fingerprint, so the
    soft-update write AND the immediate refresh still run — v4.7.9 behaviour."""
    from custom_components.mycupra_connect.coordinator import entry_settings_fingerprint

    data = {CONF_BRAND: "volkswagen", CONF_USERNAME: "u", CONF_PASSWORD: "p"}
    entry = SimpleNamespace(
        entry_id="e1", data=data, options={CONF_SCAN_INTERVAL: 30},
    )
    coord = _coord_stub()
    # Fingerprint of an OLDER state (a prior self-write) — must NOT match the live
    # (data, {scan_interval: 30}) entry, so the listener falls through.
    coord._self_entry_write_fp = entry_settings_fingerprint(data, {})

    hass = _run_listener(entry, coord)

    coord.async_request_refresh.assert_awaited_once()
    hass.config_entries.async_reload.assert_not_called()  # not a reload key
    hass.config_entries.async_update_entry.assert_called_once()  # soft-update ran


def test_self_update_entry_records_the_resulting_fingerprint() -> None:
    """``_self_update_entry`` stamps the fingerprint of the state it is about to
    write, so a listener firing afterwards recognises it. Race-free: HA runs the
    listener as a task after the (synchronous) write, observing the final state."""
    from custom_components.mycupra_connect.coordinator import (
        VagConnectCoordinator,
        entry_settings_fingerprint,
    )

    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c.entry = SimpleNamespace(data={"a": 1}, options={"keep": True})
    c.hass = MagicMock()
    new_data = {"a": 1, "supplementary_authproxy_cookies": [{"n": "v"}]}

    c._self_update_entry(data=new_data)

    # options untouched -> fingerprint is over (new_data, existing options)
    assert c._self_entry_write_fp == entry_settings_fingerprint(
        new_data, {"keep": True}
    )
    c.hass.config_entries.async_update_entry.assert_called_once()
    assert c.hass.config_entries.async_update_entry.call_args.kwargs == {
        "data": new_data
    }


def test_fingerprint_is_key_order_independent_and_hashed() -> None:
    from custom_components.mycupra_connect.coordinator import entry_settings_fingerprint

    a = entry_settings_fingerprint({"x": 1, "y": 2}, {"o": 1})
    b = entry_settings_fingerprint({"y": 2, "x": 1}, {"o": 1})
    assert a == b
    assert a != entry_settings_fingerprint({"x": 1, "y": 3}, {"o": 1})
    # A SHA-256 hex digest — no raw cookie/token material lingers in the value.
    assert len(a) == 64 and all(ch in "0123456789abcdef" for ch in a)


# ── (2) one silent-resume GET per cycle ──────────────────────────────────────

# ── (3) manual refresh recomputes channel_status ─────────────────────────────

def test_manual_refresh_recomputes_channel_status(monkeypatch) -> None:
    from custom_components.mycupra_connect import coordinator as coord_mod
    from custom_components.mycupra_connect.cariad import vehicle_cache as vc
    from custom_components.mycupra_connect.cariad.models import VehicleData

    c = coord_mod.VagConnectCoordinator.__new__(coord_mod.VagConnectCoordinator)
    c._started = True
    vin = "WVWZZZ1JZXW000001"
    vd = VehicleData(vin=vin, battery_soc=42)

    client = MagicMock()
    client.get_status = AsyncMock(return_value=vd)
    c._cariad_client = client
    c.vehicles = {vin: {}}
    c._vehicles_lock = threading.Lock()
    c._push_official_mode = MagicMock()
    c._wire_dataset_archive = MagicMock()
    c._refresh_mbb_command_capabilities = AsyncMock()

    async def _merge(_vin, result):
        result.source_channel = "eu_data_act"
        return result

    c._merge_supplementary = _merge

    async def _enrich(data):
        return data

    c._enrich = _enrich
    c._apply_optimistic_hold = lambda _vin, data: data
    c._persist_website_cookies = MagicMock()
    c._persist_supplementary_cookies = MagicMock()
    c._persist_companion_rate_limit = MagicMock()
    c._compute_channel_status = MagicMock(return_value={"eu_data_act": "active"})
    monkeypatch.setattr(vc, "reconcile", lambda old, new: (new, []))

    out = asyncio.run(c._async_update_data())

    c._compute_channel_status.assert_called_once()
    assert c._compute_channel_status.call_args.args[0] == vin
    assert out[vin]["channel_status"] == {"eu_data_act": "active"}


def test_manual_refresh_channel_status_is_fail_soft(monkeypatch) -> None:
    """A compute hiccup must never sink the refresh; the snapshot still lands."""
    from custom_components.mycupra_connect import coordinator as coord_mod
    from custom_components.mycupra_connect.cariad import vehicle_cache as vc
    from custom_components.mycupra_connect.cariad.models import VehicleData

    c = coord_mod.VagConnectCoordinator.__new__(coord_mod.VagConnectCoordinator)
    c._started = True
    vin = "WVWZZZ1JZXW000002"
    vd = VehicleData(vin=vin, battery_soc=10)

    client = MagicMock()
    client.get_status = AsyncMock(return_value=vd)
    c._cariad_client = client
    c.vehicles = {vin: {}}
    c._vehicles_lock = threading.Lock()
    c._push_official_mode = MagicMock()
    c._wire_dataset_archive = MagicMock()
    c._refresh_mbb_command_capabilities = AsyncMock()

    async def _merge(_vin, result):
        return result

    c._merge_supplementary = _merge

    async def _enrich(data):
        return data

    c._enrich = _enrich
    c._apply_optimistic_hold = lambda _vin, data: data
    c._persist_website_cookies = MagicMock()
    c._persist_supplementary_cookies = MagicMock()
    c._persist_companion_rate_limit = MagicMock()
    c._compute_channel_status = MagicMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(vc, "reconcile", lambda old, new: (new, []))

    out = asyncio.run(c._async_update_data())  # must not raise
    assert vin in out


# ── (4) provenance falls back to the primary channel ─────────────────────────

def _merge_coord(suppliers):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c._cariad_client = MagicMock()
    c._cariad_client.supplementary_readers = MagicMock(return_value=suppliers)
    c._primary_channel_name = MagicMock(return_value="website_authproxy")
    c._read_priority_channel = MagicMock(return_value=None)
    c._persist_supplementary_cookies = MagicMock()
    return c


def test_provenance_falls_back_to_primary_when_supplier_contributes_nothing() -> None:
    from custom_components.mycupra_connect.cariad.models import VehicleData

    async def _none_reader():
        return None

    c = _merge_coord([("eu_data_act", _none_reader())])
    primary = VehicleData(vin="WVWZZZ1JZXW000003", battery_soc=55)
    primary.source_channel = None

    out = asyncio.run(c._merge_supplementary("WVWZZZ1JZXW000003", primary))

    # A supplier that returned nothing must not blank the origin — the sensor
    # would otherwise flip to unknown between polls.
    assert out.source_channel == "website_authproxy"
