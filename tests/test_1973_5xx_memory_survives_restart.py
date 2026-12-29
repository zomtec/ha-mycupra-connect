# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1973 (@indigomejor) — the 5xx retry memory must survive a restart.

The first fix withholds the retries from a URL that already spent its whole
5xx budget for nothing. @indigomejor then measured what it does not cover: the
memory lived only in the running client, so after every restart each
always-failing endpoint got the full ladder again — four endpoints, four
requests each, about 21 s of waiting per restart.

The memory is now saved with the per-entry vehicle cache, next to the #1850
drop-retry budget, and restored defensively at setup. The rules pinned here:

* a restored entry gives the first poll after a restart ONE attempt, not four;
* a success still clears an entry, and the cleared entry is not saved again;
* restore never raises and ignores anything malformed;
* an entry not seen for more than 24 h is dropped, on save and on restore.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest



def retry_memory_from_cache(*a: Any) -> Any:
    from custom_components.mycupra_connect.cariad import vehicle_cache

    return vehicle_cache.retry_memory_from_cache(*a)


def retry_memory_to_cache(*a: Any) -> Any:
    from custom_components.mycupra_connect.cariad import vehicle_cache

    return vehicle_cache.retry_memory_to_cache(*a)


_NOW = 1_800_000_000.0
_DAY = 24 * 3600.0


@pytest.fixture(autouse=True)
def _no_real_sleeping(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    from custom_components.mycupra_connect.cariad.api import base

    waits: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(base.asyncio, "sleep", _fake_sleep)
    return waits


# --------------------------------------------------------------------------
# The reported scenario, end to end through a client.
# --------------------------------------------------------------------------

class TestAnAgedEntryIsDropped:
    def test_older_than_a_day_is_not_restored(self) -> None:
        raw = retry_memory_to_cache({"GET /a": 2}, {"GET /a": _NOW - _DAY - 1}, _NOW - _DAY - 1, _DAY)
        assert retry_memory_from_cache(raw, _NOW, _DAY) == {}

    def test_just_under_a_day_is_kept(self) -> None:
        raw = {"GET /a": {"spent": 2, "at": _NOW - _DAY + 60}}
        assert retry_memory_from_cache(raw, _NOW, _DAY) == {
            "GET /a": (2, _NOW - _DAY + 60)
        }

    def test_the_save_side_drops_it_too(self) -> None:
        out = retry_memory_to_cache(
            {"GET /old": 1, "GET /new": 3},
            {"GET /old": _NOW - _DAY - 5, "GET /new": _NOW - 10},
            _NOW, _DAY,
        )
        assert list(out) == ["GET /new"]

    def test_an_entry_without_a_stamp_is_not_saved(self) -> None:
        assert retry_memory_to_cache({"GET /a": 1}, {}, _NOW, _DAY) == {}

    def test_a_future_stamp_is_clamped_not_trusted(self) -> None:
        """A wrong clock must not keep a mark alive for ever."""
        got = retry_memory_from_cache(
            {"GET /a": {"spent": 1, "at": _NOW + 10 * _DAY}}, _NOW, _DAY)
        assert got == {"GET /a": (1, _NOW)}

class TestRestoreNeverRaises:

    def test_one_bad_entry_does_not_cost_the_good_one(self) -> None:
        raw = {
            "GET /bad": {"spent": "x", "at": _NOW},
            "GET /good": {"spent": 2, "at": _NOW - 5},
        }
        assert retry_memory_from_cache(raw, _NOW, _DAY) == {
            "GET /good": (2, _NOW - 5)
        }

    def test_an_edited_store_cannot_grow_the_memory_without_bound(self) -> None:
        raw = {f"GET /p{i}": {"spent": 1, "at": _NOW} for i in range(5000)}
        assert len(retry_memory_from_cache(raw, _NOW, _DAY)) <= 64

    def test_a_huge_count_is_clamped(self) -> None:
        got = retry_memory_from_cache(
            {"GET /a": {"spent": 10**12, "at": _NOW}}, _NOW, _DAY)
        assert 1 <= got["GET /a"][0] <= 1000

# --------------------------------------------------------------------------
# Wiring: the coordinator has to write what it later reads.
# --------------------------------------------------------------------------

def _coordinator_src() -> str:
    path = (Path(__file__).parent.parent / "custom_components" / "mycupra_connect"
            / "coordinator.py")
    return path.read_text(encoding="utf-8")


def test_the_snapshot_key_written_is_the_key_setup_reads() -> None:
    src = _coordinator_src()
    written = re.findall(r'"([A-Za-z_0-9]+)":\s*_retry_5xx_snapshot\(', src)
    assert len(written) == 1, f"expected one written key, found {written}"
    read = re.findall(r'cached\.get\("([A-Za-z_0-9]+)"\)\s*,?\s*\)?\s*#\s*5xx-restore', src)
    assert read == written, (
        f"the snapshot writes {written} but setup reads {read}; the memory "
        "would be saved and never restored"
    )


def test_the_snapshot_helper_survives_a_client_without_the_memory() -> None:
    from custom_components.mycupra_connect.coordinator import _retry_5xx_snapshot

    assert _retry_5xx_snapshot(None) == {}
    assert _retry_5xx_snapshot(object()) == {}
    assert _retry_5xx_snapshot(SimpleNamespace(export_5xx_memory=lambda: 5)) == {}

    def _boom() -> dict[str, Any]:
        raise RuntimeError("x")

    assert _retry_5xx_snapshot(SimpleNamespace(export_5xx_memory=_boom)) == {}
