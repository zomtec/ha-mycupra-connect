# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2241 — a command is not sent again after a 429.

Reported by @driemeier for Škoda remote commands. On a 429 without
``Retry-After`` the shared ``base._request`` sent the same request again after
5, 10 and 20 s, so one press could reach the backend four times, and four
refusals then paused every request of the account, reads included, for
30 minutes.

Now a call with a write method (``_WRITE_METHODS``) raises the 429 at once:
one request, no sleep, no account pause. Reads keep the repeats and the pause
after four refusals; ``send_once=False`` keeps them for a POST that only
reads (Škoda charging statistics), and ``send_once=True`` sends a read
once (Škoda warning lights, see ``test_2241_skoda_warning_lights_every_6h``).
A ``Retry-After`` is unchanged; a 5xx or a broken connection on a command is
covered by ``test_2241_command_not_repeated_after_5xx``.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.mycupra_connect.cariad.api import base
from custom_components.mycupra_connect.cariad.exceptions import APIError

class _Resp:
    def __init__(self, status: int, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers: dict[str, str] = {"Content-Type": "application/json", **(headers or {})}

    async def text(self, **_kw: Any) -> str:
        return "error body"

    async def json(self, **_kw: Any) -> Any:
        return {"ok": True}

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        return None


class _Session:
    """Answers from a script; records method and URL of every send.

    A script entry is a status, or ``(status, headers)``.
    """

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.sent: list[tuple[str, str]] = []

    def request(self, method: str, url: str, **_kw: Any) -> _Resp:
        self.sent.append((method, url))
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, tuple):
            return _Resp(step[0], step[1])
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


# ── commands ──────────────────────────────────────────────────────────────


# ── reads ─────────────────────────────────────────────────────────────────


# ── the real callers ──────────────────────────────────────────────────────


@pytest.mark.parametrize("brand", ["seat", "cupra"])
def test_seat_cupra_command_through_its_own_request_goes_out_once(
    brand: str, sleeps: list[float]
) -> None:
    """SEAT/CUPRA wrap the shared ``_request`` with their own; a command 429
    must not be repeated there either."""
    from unittest.mock import MagicMock

    from custom_components.mycupra_connect.cariad.api.seat_cupra import SeatCupraClient

    session = _Session([429, 200, 200, 200])
    c = SeatCupraClient(MagicMock(), brand, "u@t.invalid", "pw")
    c._session = session  # type: ignore[assignment]
    c._tokens = SimpleNamespace(access_token="tok-old")  # type: ignore[assignment]

    with pytest.raises(APIError) as exc:
        _run(c._post("https://ola.prod.code.seat.cloud.vwgroup.com/v1/vehicles/X/honk-and-flash", json={}))

    assert exc.value.status == 429
    assert len(session.sent) == 1
