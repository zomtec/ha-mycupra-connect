# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2159 — a retry sends the caller's headers and timeout again.

@matroeh traced intermittently empty Škoda charging-statistics sensors (last
session energy and AC/DC type going ``unknown`` about once an hour) to the
shared ``base._request``: it pops ``headers`` and ``timeout`` out of ``kwargs``
and then retries with ``**kwargs`` alone. After a 401 and a token refresh the
retry therefore went out without ``X-Brand``, ``X-Device-Timezone`` and
``X-Api-Version`` and with the 60 s default instead of the caller's 30 s; on his
installation that retry answered 404. With the options kept, his live retry
after a real 401 answered 200.

The same omission sat in all four recursive paths (401, 429 without
``Retry-After``, 5xx, transient network error), so each is pinned here, plus
the real caller, plus two things the fix must not break: ``Authorization`` is
rebuilt from the CURRENT token on every attempt, and the caller's own dict is
not written into.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

class _Resp:
    def __init__(self, status: int) -> None:
        self.status = status
        self.headers: dict[str, str] = {"Content-Type": "application/json"}

    async def text(self, **_kw: Any) -> str:
        return "error body"

    async def json(self, **_kw: Any) -> Any:
        return {"ok": True}

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        return None


class _Session:
    """Answers from a script and records the headers and timeout of every send.

    A script entry that is an exception is raised at send time, which is where
    aiohttp raises a refused connection or a dropped server.
    """

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.sent: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kw: Any) -> _Resp:
        # A copy: the code under test may keep using the dict it passed.
        self.sent.append({"headers": dict(kw.get("headers") or {}),
                          "timeout": kw.get("timeout")})
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return _Resp(step)


@pytest.fixture(autouse=True)
def _no_real_sleeping(monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.mycupra_connect.cariad.api import base

    async def _fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(base.asyncio, "sleep", _fake_sleep)


def _run(coro: Any) -> Any:
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.mark.parametrize("brand", ["seat", "cupra"])
def test_ola_retry_after_a_server_error_keeps_the_app_headers(brand: str) -> None:
    """SEAT/CUPRA put the app headers in through their own ``_request`` and
    pass them to the shared one as caller headers; the 403 fallback chain is
    keyed on ``_attempt``. With the headers lost, a 5xx retry (``_attempt``
    1, 2, 3) therefore went out with the older fallback app version and then
    with no app headers at all. It now keeps the set of the first attempt.
    The 403 fallback chain itself is not touched by this (its own tests)."""
    from unittest.mock import MagicMock

    from custom_components.mycupra_connect.cariad._ola_headers import get_ola_headers
    from custom_components.mycupra_connect.cariad.api.seat_cupra import SeatCupraClient

    session = _Session([500, 503, 200])
    c = SeatCupraClient(MagicMock(), brand, "u@t.invalid", "pw")
    c._session = session  # type: ignore[assignment]
    c._tokens = SimpleNamespace(access_token="tok-old")  # type: ignore[assignment]
    primary = get_ola_headers(brand)

    result = _run(c._request("GET", "https://ola.prod.code.seat.cloud.vwgroup.com/v1/x"))

    assert result == {"ok": True}
    assert len(session.sent) == 3
    for sent in session.sent:
        for key, value in primary.items():
            assert sent["headers"].get(key) == value, (key, sent["headers"])
