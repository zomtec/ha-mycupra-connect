# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2241 follow-up — a command is not sent again after a 5xx or a broken connection.

The shared ``base._request`` sent every request again after 3, 6 and 12 s on
HTTP 500/502/503/504 and on a transient network error, commands included. The
backend accepts a command and runs it on the car later, so a 5xx, a timeout, a
dropped connection or a broken answer does not show whether the first send
already reached the car, and the repeat could flash, honk or wake it a second
time. A failed connect could not have reached it, but its repeat would run the
command up to 21 s after the press, possibly next to a second press.

A call that is sent once (``send_once``, by default every ``_WRITE_METHODS``
call) now raises at once on all of these. Reads keep their repeats, a
write-method call marked as a read (``send_once=False``) does too, and the 401
refresh with its one retry is unchanged.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from custom_components.mycupra_connect.cariad.api import base
from custom_components.mycupra_connect.cariad.exceptions import APIError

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
    """Answers from a script (a status, or an exception raised at send time)."""

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.sent: list[tuple[str, str]] = []

    def request(self, method: str, url: str, **_kw: Any) -> _Resp:
        self.sent.append((method, url))
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return _Resp(step)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waited: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(base.asyncio, "sleep", _fake_sleep)
    return waited


def _run(coro: Any) -> Any:
    return asyncio.new_event_loop().run_until_complete(coro)


# ── commands: sent once ───────────────────────────────────────────────────


# ── reads: repeats kept ───────────────────────────────────────────────────


# ── real callers ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("brand", ["seat", "cupra"])
def test_seat_cupra_command_5xx_through_its_own_request_goes_out_once(
    brand: str, sleeps: list[float]
) -> None:
    from custom_components.mycupra_connect.cariad.api.seat_cupra import SeatCupraClient

    session = _Session([503, 200, 200, 200])
    c = SeatCupraClient(MagicMock(), brand, "u@t.invalid", "pw")
    c._session = session  # type: ignore[assignment]
    c._tokens = SimpleNamespace(access_token="tok-old")  # type: ignore[assignment]

    with pytest.raises(APIError) as exc:
        _run(c._post("https://ola.prod.code.seat.cloud.vwgroup.com/v1/vehicles/X/honk-and-flash", json={}))

    assert exc.value.status == 503
    assert len(session.sent) == 1
