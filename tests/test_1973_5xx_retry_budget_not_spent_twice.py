# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1973 — a URL that spends its whole 5xx retry budget does not get it again.

@indigomejor measured this on a Škoda Octavia (petrol, MySkoda app login plus
EU Data Act portal), parked, over four polls, by temporarily adding the request
path to the "Server error" debug line. Two endpoints answered 500 on every
attempt of every poll:

* ``GET /api/v2/connection-status/{vin}/readiness``
* ``GET /api/v1/vehicle-information/{vin}/software-version/update-status``

and a third, ``/api/v1/vehicle-automatization/{vin}/departure/timers``, once
right after startup. His own correction of the arithmetic is the point of this
file: "the 4th attempt also goes out and then raises, so each chain is 4
requests and it is 8 failed requests per poll" — not the six the issue title
was opened with. ``base._request`` retries a 5xx while ``_attempt < 3`` with
``(2 ** _attempt) * 3`` seconds between, which is attempts at 0/3/6/12 s, so
four requests buy exactly what the first one already said.

**What is pinned here, and what deliberately is not.** Only the RETRIES are
withheld, and only from a URL that already spent the whole budget for nothing.
One attempt still goes out on every poll. That is what makes the change safe
without answering the question #1973 could not settle — whether such an
endpoint is merely unprovisioned for that car, in which case the 500 is
permanent, or genuinely flapping. A transient outage recovers on the next poll
and clears the mark (``test_a_success_restores_the_budget``); a permanent one
costs one request per poll instead of four. Skipping the call outright is NOT
done: it would need a re-probe schedule and could only save one more request.

The other unknown from #1973 is also still open and not pinned here: whether
"more during a drive" means more polls or more failures per poll. He measured a
parked car.
"""
from __future__ import annotations


import pytest

@pytest.fixture(autouse=True)
def _no_real_sleeping(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The real ladder waits 3+6+12 s per chain. Record the waits instead.

    Recorded rather than merely silenced, because one test asserts that a
    suppressed poll does not sleep at all — a suppression that still waited
    would keep the poll slow while hiding it from a request count.
    """
    from custom_components.mycupra_connect.cariad.api import base

    waits: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(base.asyncio, "sleep", _fake_sleep)
    return waits


class TestTheKey:
    def test_the_query_string_is_not_part_of_it(self) -> None:
        """Otherwise a cursor or timestamp in the query mints a fresh key every
        poll: the memory grows without bound and never matches."""
        from custom_components.mycupra_connect.cariad.api.base import _5xx_budget_key

        assert _5xx_budget_key("GET", "https://h/p?a=1") == _5xx_budget_key(
            "GET", "https://h/p?a=2"
        )

    def test_the_method_is_part_of_it(self) -> None:
        from custom_components.mycupra_connect.cariad.api.base import _5xx_budget_key

        assert _5xx_budget_key("GET", "https://h/p") != _5xx_budget_key(
            "POST", "https://h/p"
        )
