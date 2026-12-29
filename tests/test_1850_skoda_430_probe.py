# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1850 (@indigomejor) — one probe request after 30 min of a Škoda 430 hold.

Decision of the maintainer, 2026-12-01: the flat 2 h hold after an HTTP 430 is
kept as the ceiling, but after ``_SKODA_430_PROBE_S`` (30 min) exactly ONE
request is let through. A 429 / 430 on it starts the full 2 h hold again from
that moment; a success lifts the hold. The 429 hold and every other brand are
unchanged.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.mycupra_connect.cariad.api import base
from custom_components.mycupra_connect.cariad.api.base import (
    _LOCKOUT_430_S,
    _SKODA_430_PROBE_S,
)
from custom_components.mycupra_connect.cariad.api.vw_eu import VWEUClient
from custom_components.mycupra_connect.cariad.exceptions import APIError
from custom_components.mycupra_connect.cariad.models import TokenSet

_URL = "https://example.invalid/x"
_SLEEP = "custom_components.mycupra_connect.cariad.api.base.asyncio.sleep"


def _resp(status: int, headers: dict[str, str] | None = None) -> AsyncMock:
    resp = AsyncMock()
    resp.status = status
    resp.headers = {"Content-Type": "application/json", **(headers or {})}
    resp.json = AsyncMock(return_value={"ok": True})
    resp.text = AsyncMock(return_value="")
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    return resp


def _client(cls: type, responses: list[AsyncMock]) -> tuple[object, dict]:
    calls = {"i": 0}

    def side_effect(*_a: object, **_k: object) -> AsyncMock:
        r = responses[min(calls["i"], len(responses) - 1)]
        calls["i"] += 1
        if isinstance(r, BaseException):
            raise r
        return r

    session = MagicMock()
    session.request = MagicMock(side_effect=side_effect)
    client = cls(session, "u@t.de", "pw")
    client._tokens = TokenSet("acc", "ref", "id")
    return client, calls


class _Clock:
    """Controllable replacement for ``time.monotonic`` inside base."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    c = _Clock()
    with patch.object(base.time, "monotonic", new=c), patch(_SLEEP, new=AsyncMock()):
        yield c


async def _get(client) -> object:
    return await client._request("GET", _URL)


async def _held_by_430(responses: list[AsyncMock], cls: type):
    client, calls = _client(cls, [_resp(430), *responses])
    with pytest.raises(APIError):
        await _get(client)
    assert calls["i"] == 1
    assert client._rate_lockout_remaining() > _LOCKOUT_430_S - 5
    return client, calls


def test_probe_delay_is_30_minutes_and_below_the_hold() -> None:
    assert _SKODA_430_PROBE_S == 1800
    assert _SKODA_430_PROBE_S < _LOCKOUT_430_S


@pytest.mark.asyncio
async def test_other_brands_keep_the_flat_hold(clock: _Clock) -> None:
    client, calls = await _held_by_430([_resp(200)], cls=VWEUClient)
    clock.now += _SKODA_430_PROBE_S + 1
    with pytest.raises(APIError):
        await _get(client)
    assert calls["i"] == 1


# --- review round: exactly one request, and a probe that fails for another reason
