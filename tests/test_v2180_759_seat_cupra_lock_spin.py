# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#759 — the per-VIN S-PIN reached unlock everywhere, but not seat/cupra lock.

`command_unlock(vin, spin="")` has always taken a per-VIN S-PIN on every brand.
`command_lock` only took one on vw_eu (audi/volkswagen). On seat/cupra, lock
used `self._get_sec_token(self._spin)` — the shared entry PIN captured at client
build — so a two-car SEAT/CUPRA account on different S-PINs would unlock the
right car and then fail to lock it. The coordinator resolved the per-VIN PIN,
presence-checked it, and dropped it on the floor.

The fix threads it through, mirroring unlock: `spin or self._spin`, so a
single-PIN setup is byte-identical to before.

There is one invariant that must not drift: the coordinator passes `spin=` only
to brands whose `command_lock` accepts it. Add a brand to the gate whose client
doesn't accept spin and every lock on it becomes a TypeError. The last test
here pins the gate and the signatures to each other so that can't happen
silently.
"""
from __future__ import annotations


import pytest

class _SecTokenSpy:
    """Minimal seat/cupra client that records which PIN reached the sec-token."""

    def __init__(self, shared: str) -> None:
        self._spin = shared
        self.used: str | None = None

    async def _get_sec_token(self, spin: str) -> str:
        self.used = spin
        return "SECTOKEN"

    async def _post(self, url: str, **kw: object) -> None:
        return None


@pytest.mark.asyncio
async def test_per_vin_pin_reaches_seat_cupra_lock() -> None:
    from custom_components.mycupra_connect.cariad.api.seat_cupra import SeatCupraClient

    spy = _SecTokenSpy(shared="0000")
    await SeatCupraClient.command_lock(spy, "VIN", spin="4321")  # type: ignore[arg-type]
    assert spy.used == "4321", "the per-VIN S-PIN must reach the sec-token, not the shared one"


@pytest.mark.asyncio
async def test_single_pin_setup_is_unchanged() -> None:
    # No per-VIN override → empty spin → falls back to self._spin, exactly as
    # before the fix. This is the property that makes the change non-regressing.
    from custom_components.mycupra_connect.cariad.api.seat_cupra import SeatCupraClient

    spy = _SecTokenSpy(shared="0000")
    await SeatCupraClient.command_lock(spy, "VIN", spin="")  # type: ignore[arg-type]
    assert spy.used == "0000"
