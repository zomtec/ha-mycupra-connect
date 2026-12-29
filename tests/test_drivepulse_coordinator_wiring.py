# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Held push source (a linked DrivePulse device): coordinator wiring.

The merge and the cache each have their own tests for this source class. These
pin what only the coordinator decides:

* the stale-data verdict ignores a held reading in all three places it looks
  (changed values, the per-field stamps, the live-contributor proxy);
* the supplier is offered only while something fresh is held for THAT car, and
  it is handed the drivetrain flags already on record;
* a held reading alone never revives a poll that brought no data;
* the paths that show the last snapshot again drop a held value once nothing
  fresh backs it, and every such path does so (walked from the source, so a
  path added later cannot be forgotten).
"""
from __future__ import annotations

import asyncio
import inspect
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.mycupra_connect import coordinator as coordinator_module
from custom_components.mycupra_connect.const import (
    CONF_DRIVEPULSE_LINKS,
    DRIVEPULSE_HOLD_S,
)
from custom_components.mycupra_connect.coordinator import VagConnectCoordinator, _capture_age_s, _has_live_contributor, _release_held, _values_moved

VIN = "WVWZZZTESTFAKE001"


def _ago(minutes: float) -> str:
    return (datetime.now(tz=timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _portal_client(readers: Any = None) -> Any:
    """A client whose primary channel is the EU Data Act portal (a batch)."""
    client = MagicMock()
    client._eu_portal = object()
    client.supplementary_readers = readers
    return client


def _coord_stub(
    client: Any,
    *,
    hold: Any = None,
    vehicles: dict[str, dict[str, Any]] | None = None,
) -> Any:
    """Minimal coordinator stub with the methods under test bound to it."""
    stub = type("S", (), {})()
    stub._cariad_client = client
    stub.entry = MagicMock()
    stub.entry.data = {}
    stub.entry.options = {}
    stub.vehicles = vehicles or {}
    stub._vehicles_lock = threading.Lock()
    stub.hass = MagicMock()
    stub._drivepulse_hold = hold
    for name in (
        "_primary_channel_name",
        "_read_priority_channel",
        "_held_supplier",
        "_without_stale_held",
        "_drop_stale_held_in_place",
        "_merge_supplementary",
        "_revive_from_supplementary",
        "_merge_official_live",
        "_async_setup_drivepulse_hold",
        "_start_drivepulse_hold",
        "_async_stop_drivepulse_hold",
    ):
        setattr(stub, name, getattr(VagConnectCoordinator, name).__get__(stub))
    return stub


class TestStaleVerdictIgnoresAHeldReading:
    def test_a_changed_held_value_is_not_proof_of_a_live_feed(self) -> None:
        batch = {"fuel_level": 40, "field_sources": {"fuel_level": "eu_data_act"}}
        held = {"fuel_level": 35, "field_sources": {"fuel_level": "drivepulse"}}
        # the held source takes the field over, and later hands it back
        assert _values_moved(batch, held) is None
        assert _values_moved(held, batch) is None

    def test_control_a_changed_batch_value_still_counts(self) -> None:
        before = {"fuel_level": 40, "field_sources": {"fuel_level": "eu_data_act"}}
        after = {"fuel_level": 35, "field_sources": {"fuel_level": "eu_data_act"}}
        assert _values_moved(before, after) == "fuel_level"

    def test_a_held_token_is_not_a_live_contributor(self) -> None:
        assert not _has_live_contributor({"source_channel": "drivepulse"})
        assert not _has_live_contributor(
            {"source_channel": "drivepulse+eu_data_act"})

    def test_control_a_real_live_channel_beside_it_still_counts(self) -> None:
        assert _has_live_contributor(
            {"source_channel": "drivepulse+website_authproxy"})

    def test_a_held_stamp_does_not_date_a_frozen_feed(self) -> None:
        four_days = 4 * 24 * 60
        age = _capture_age_s({
            "source_channel": "drivepulse+eu_data_act",
            "last_seen_at": _ago(four_days),
            "field_sources": {
                "fuel_level": "drivepulse", "battery_soc": "eu_data_act",
            },
            "field_captured_ts": {
                "fuel_level": _ago(2), "battery_soc": _ago(four_days),
            },
        })
        assert age is not None and age > 3.9 * 86400, (
            f"the dongle's two-minute-old stamp dated a feed frozen for four "
            f"days; got {age}"
        )

    def test_control_the_same_stamp_owned_by_the_batch_does_date_it(self) -> None:
        four_days = 4 * 24 * 60
        age = _capture_age_s({
            "source_channel": "eu_data_act",
            "last_seen_at": _ago(four_days),
            "field_sources": {
                "fuel_level": "eu_data_act", "battery_soc": "eu_data_act",
            },
            "field_captured_ts": {
                "fuel_level": _ago(2), "battery_soc": _ago(four_days),
            },
        })
        assert age is not None and age < 600


class TestEveryPathThatShowsTheLastSnapshotAgainIsCovered:
    """Walked from the source rather than listed by hand.

    The paths that publish the last snapshot again skip ``reconcile``, so a
    held value would outlive its hold time there. A path added later would be
    a silent hole; this fails instead.
    """

    def test_the_path_without_a_marker_goes_through_the_drop_too(self) -> None:
        """The poll loop's last fallback republishes without setting the marker."""
        source = inspect.getsource(coordinator_module)
        guarded = re.compile(
            r"self\._redecide_stale\(\s*"
            r"self\._without_stale_held\(vin, self\.vehicles\.get\(vin, \{\}\)\)"
        )
        assert guarded.search(source), "control: the guarded form must be there"
        assert "self._redecide_stale(self.vehicles.get(vin" not in source

    def test_the_manual_refresh_drops_before_it_keeps_the_last_snapshot(
        self,
    ) -> None:
        source = inspect.getsource(coordinator_module)
        assert source.count("self._drop_stale_held_in_place(vin)") >= 2

    def test_the_restored_snapshot_is_stripped(self) -> None:
        source = inspect.getsource(VagConnectCoordinator._async_connect_phone)
        assert "restored = dict(strip_held(vdata))" in source
        assert "restored = dict(vdata)" not in source

class TestAHeldReadingNeverReachesAThirdParty:
    """ABRP is the one place a reading leaves Home Assistant."""

    def test_a_held_state_of_charge_does_not_open_the_send_gate(self) -> None:
        from custom_components.mycupra_connect import abrp

        held = {"battery_soc": 62, "field_sources": {"battery_soc": "drivepulse"}}
        batch = {"battery_soc": 62, "field_sources": {"battery_soc": "eu_data_act"}}
        assert not abrp.has_sendable_soc(held)
        assert abrp.has_sendable_soc(batch)

    def test_the_coordinator_gate_asks_that_question(self) -> None:
        source = inspect.getsource(VagConnectCoordinator)
        assert "_abrp.has_sendable_soc(vehicle)" in source

    def test_a_change_in_a_held_value_is_not_a_change_for_abrp(self) -> None:
        from custom_components.mycupra_connect import abrp

        def _snap(soc: int, owner: str) -> dict[str, Any]:
            return {"battery_soc": soc, "field_sources": {"battery_soc": owner}}

        assert abrp.telemetry_fingerprint(
            _snap(62, "drivepulse")
        ) == abrp.telemetry_fingerprint(_snap(40, "drivepulse"))
        # control: the same change on a batch value is a change
        assert abrp.telemetry_fingerprint(
            _snap(62, "eu_data_act")
        ) != abrp.telemetry_fingerprint(_snap(40, "eu_data_act"))


class TestTheEventHandlerRunsInTheEventLoop:
    def test_the_bus_listener_is_a_callback(self) -> None:
        """Without ``@callback`` Home Assistant runs a listener in a worker
        thread, where the hold's dict and its delayed save must not be touched."""
        from homeassistant.core import is_callback

        from custom_components.mycupra_connect.held_push import DrivePulseHold

        assert is_callback(DrivePulseHold._handle)


class TestADamagedOwnerEntryReadsAsNotHeld:
    """An owner read out of a snapshot can come from the cache on disk. A bare
    ``in`` on the frozenset hashes its left side and raises on a list; that
    check runs for every car, linked or not."""

    BAD: Any = ["drivepulse"]

    def test_the_helper(self) -> None:
        from custom_components.mycupra_connect.cariad._channel_merge import (
            is_held_source,
        )

        assert is_held_source("drivepulse")
        for other in (
            "eu_data_act", "", None, 5, ["drivepulse"], {"drivepulse": 1},
            ("drivepulse",),
        ):
            assert not is_held_source(other), other

    def test_every_check_on_a_snapshot_owner_goes_through_the_helper(self) -> None:
        """Walked from the source, so a check added later cannot bypass it.

        A bare ``in _HELD_PUSH_SOURCES`` is fine for a channel name the code
        produced itself (the names below) and wrong for anything else.
        """
        from pathlib import Path

        produced_by_code = {"nm", "name", "n", "t", "tok", "_tok", "preferred", "owner"}
        pattern = re.compile(r"([^\s(\[]+)\s+(?:not\s+)?in _HELD_PUSH_SOURCES")
        seen = 0
        for path in Path(coordinator_module.__file__).parent.rglob("*.py"):
            lines = path.read_text(encoding="utf-8").splitlines()
            for lineno, line in enumerate(lines, 1):
                for match in pattern.finditer(line):
                    seen += 1
                    assert match.group(1) in produced_by_code, (
                        f"{path.name}:{lineno}: {line.strip()}"
                    )
        assert seen >= 10, "control: the pattern must find the known sites"


def test_the_hold_time_is_seven_days() -> None:
    """The documentation says seven days; the constant must say the same."""
    assert DRIVEPULSE_HOLD_S == 7 * 24 * 3600


class TestReleasingAHeldField:
    def test_the_token_stays_while_another_field_is_still_held(self) -> None:
        data: dict[str, Any] = {
            "fuel_level": 50,
            "range_km": 300,
            "source_channel": "drivepulse+plugandplay",
            "field_sources": {"fuel_level": "drivepulse", "range_km": "drivepulse"},
            "field_captured_ts": {"fuel_level": "a", "range_km": "b"},
        }
        _release_held(data, ["fuel_level"])
        assert data["field_sources"] == {"range_km": "drivepulse"}
        assert data["field_captured_ts"] == {"range_km": "b"}
        assert data["source_channel"] == "drivepulse+plugandplay"
        assert data["fuel_level"] == 50, "the value is the caller's business"
        _release_held(data, ["range_km"])
        assert data["source_channel"] == "plugandplay"


class TestTheCarsOwnLitresOutrankAHeldPercentage:
    """The plug and play channel reports litres; with a configured tank size
    the percentage is derived from them on every poll."""

    def _coord(self, tank_cap: int) -> Any:
        coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
        coord.hass = MagicMock()
        coord.hass.async_add_executor_job = AsyncMock(return_value=None)
        coord.entry = MagicMock()
        coord.entry.data = {
            "brand": "audi_acpp", "username": "t@t.com", "password": "x",
            "spin": "", "update_interval": 300, "fuel_tank_capacity": tank_cap,
        }
        coord._vehicles_lock = threading.Lock()
        coord._cariad_client = MagicMock()
        coord._cariad_client._image_data = {}
        coord.vehicle_static_info = {}
        coord._was_available = True
        coord.data = None
        return coord

    def _data(self, owner: str) -> dict[str, Any]:
        return {
            "vin": "V",
            "fuel_level_liters": 32.5,
            "fuel_level": 80,
            "source_channel": f"{owner}+plugandplay",
            "field_sources": {
                "fuel_level": owner, "fuel_level_liters": "plugandplay",
            },
            "field_captured_ts": {"fuel_level": _ago(2)},
        }

    def test_the_derived_value_replaces_the_held_one(self) -> None:
        out = asyncio.run(self._coord(65)._enrich(self._data("drivepulse")))
        assert out["fuel_level"] == 50
        assert "fuel_level" not in out["field_sources"]
        assert "fuel_level" not in out["field_captured_ts"]
        assert out["source_channel"] == "plugandplay"

    def test_control_a_real_percentage_is_still_not_overwritten(self) -> None:
        out = asyncio.run(self._coord(65)._enrich(self._data("website_authproxy")))
        assert out["fuel_level"] == 80

    def test_control_without_a_tank_size_the_held_value_stays(self) -> None:
        out = asyncio.run(self._coord(0)._enrich(self._data("drivepulse")))
        assert out["fuel_level"] == 80
        assert out["field_sources"]["fuel_level"] == "drivepulse"


class _FakeHold:
    """Records what the coordinator asks of the hold."""

    instances: list["_FakeHold"] = []

    def __init__(self, hass: Any, entry_id: str, links: Any, hold_s: float) -> None:
        self.args = (entry_id, dict(links), hold_s)
        self.events: list[str] = []
        _FakeHold.instances.append(self)

    async def async_load(self) -> None:
        self.events.append("load")

    def async_start(self) -> None:
        self.events.append("start")

    async def async_stop(self) -> None:
        self.events.append("stop")

    async def async_discard(self) -> None:
        self.events.append("discard")


class TestTheHoldsLifecycleInTheCoordinator:
    @pytest.fixture(autouse=True)
    def _fake_hold(self, monkeypatch: Any) -> None:
        from custom_components.mycupra_connect import held_push

        _FakeHold.instances.clear()
        monkeypatch.setattr(held_push, "DrivePulseHold", _FakeHold)

    def _stub(self, links: dict[str, str] | None) -> Any:
        stub = _coord_stub(_portal_client())
        stub.entry.data = {CONF_DRIVEPULSE_LINKS: links} if links else {}
        stub.entry.entry_id = "e1"
        return stub

    def test_only_a_setup_that_succeeded_starts_listening(self) -> None:
        source = inspect.getsource(VagConnectCoordinator._async_connect_phone)
        assert source.count("self._start_drivepulse_hold()") == 1
        assert re.search(
            r"if found > 0:\n(\s*#[^\n]*\n)*\s*self\._start_drivepulse_hold\(\)\n"
            r"\s*return found > 0",
            source,
        )


class TestTheAbrpChangedSensorAsksTheSendGatesQuestion:
    """Otherwise it announces an upload the send gate then refuses, on every
    run of the automation that watches it."""

    def _is_on(self, owner: str, last: Any = None) -> Any:
        from custom_components.mycupra_connect.binary_sensor import (
            VagAbrpDataChangedSensor,
        )

        entity = MagicMock()
        entity._vehicle = {"battery_soc": 62, "field_sources": {"battery_soc": owner}}
        entity._vin = VIN
        entity.coordinator.abrp_last_sent_fingerprint = (
            {} if last is None else {VIN: last}
        )
        return VagAbrpDataChangedSensor.is_on.fget(entity)

    def test_a_held_state_of_charge_keeps_it_off(self) -> None:
        assert self._is_on("drivepulse") is False
        assert self._is_on("drivepulse", last="an earlier upload") is False

    def test_control_a_batch_state_of_charge_turns_it_on(self) -> None:
        assert self._is_on("eu_data_act") is True
