# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling someone their password is wrong at a step they only reached because
it was right.

@kalwados (#1843) added the volkswagen.de read channel on v5.0.0, received the
e-mail code, typed it, and was told:

    Login failed; your username or password are wrong

He had just proved his password — the code exists *because* the credential check
passed. He tried several times, gave up, signed in directly on volkswagen.de in
a browser, and only then could he add the channel. The message sent him looking
in the one place that could not possibly be the problem.

Two routes produced that verdict, on each of the two flows that have an OTP
step -- four sites, all fixed:

* ``_ovw_submit_otp`` (options flow + repair) mapped **every**
  ``AuthenticationError`` from the OTP POST to ``invalid_credentials``, and the
  options step set it again on the ``ok is False`` path, where the login simply
  did not complete;
* ``_wap_submit_otp`` and ``async_step_website_authproxy_otp`` are the
  setup-time twins and did exactly the same thing. He reached the options flow
  because he already had an entry; someone installing the channel for the first
  time reaches the setup flow, and would have been told the same wrong thing.
  Found while checking the callers of ``submit_otp`` for the class split below.

``submit_otp`` also conflated two outcomes under one exception class: an HTTP
error from the site (the site failing) and landing back on the challenge page
(the only outcome plausibly about the code). It raises
``AuthProxyUnavailableError`` for the first now — the class that already means
"server-side failure, not your session" — so the flow can tell a broken site
from a refused code, and neither of them is reported as a password problem.

The sibling path ``_ovw_begin_login`` was hardened for exactly this class in
#1313/#1679 ("only a genuine 401 keeps the credential verdict"). The OTP step
never was.
"""
from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock


from custom_components.mycupra_connect._vwde_reauth import VwDeReauthMixin
from custom_components.mycupra_connect.cariad.exceptions import (
    AuthenticationError,
    AuthProxyUnavailableError,
)


class _Flow(VwDeReauthMixin):
    """The mixin with only what ``_ovw_submit_otp`` touches."""

    def __init__(self, err: BaseException | None, ok: bool = True) -> None:
        self.hass = MagicMock()
        self._config_entry = MagicMock()
        self.ovw_reset()
        connector = MagicMock()
        connector.submit_otp = AsyncMock(return_value=ok, side_effect=err)
        self._ovw_connector = connector
        self.closed = False

    async def _ovw_close_session(self) -> None:
        self.closed = True

    def _ovw_capture_cookies(self) -> list[dict[str, Any]]:
        return [{"name": "sso", "value": "x"}]


def _submit(err: BaseException | None = None, ok: bool = True) -> tuple[Any, Any]:
    flow = _Flow(err, ok)
    try:
        got: Any = asyncio.run(flow._ovw_submit_otp("123456"))
        return flow, got
    except ValueError as raised:
        return flow, raised


# ── the verdict is never about the password ────────────────────────────────


def test_a_refused_code_is_reported_as_a_refused_code() -> None:
    _flow, got = _submit(AuthenticationError("OTP rejected"))
    assert isinstance(got, ValueError)
    assert str(got) == "invalid_otp"
    assert str(got) != "invalid_credentials", "the password was already accepted"


def test_a_failing_site_is_not_reported_as_a_refused_code_either() -> None:
    """An HTTP error while checking the code is the site failing. Sending the
    user round the loop for a new code cannot help."""
    _flow, got = _submit(AuthProxyUnavailableError("the site answered 502"))
    assert isinstance(got, ValueError)
    assert str(got) == "upstream_unavailable"


def test_an_unknown_failure_still_says_cannot_connect() -> None:
    _flow, got = _submit(RuntimeError("something else"))
    assert isinstance(got, ValueError)
    assert str(got) == "cannot_connect"


def test_a_good_code_still_succeeds_and_captures_the_cookies() -> None:
    flow, got = _submit(None, ok=True)
    assert got is True
    assert flow._ovw_cookies, "the session cookies are the point of the step"


def test_the_session_is_closed_on_every_path() -> None:
    """``finally`` — a half-open aiohttp session per failed attempt would leak
    one for every code the user tries."""
    for err in (None, AuthenticationError("x"), AuthProxyUnavailableError("x"),
                RuntimeError("x")):
        flow, _ = _submit(err)
        assert flow.closed, f"session left open after {type(err).__name__}"


# ── both routes through the flow ───────────────────────────────────────────


# ── the setup flow, which is the path a first-time user takes ──


# ── the two outcomes really are raised apart ───────────────────────────────


def test_submit_otp_raises_the_site_failure_as_its_own_class() -> None:
    """Checked at the source: the split has to happen in the connector, because
    by the time the flow sees one exception class the distinction is gone."""
    import inspect

    from custom_components.mycupra_connect.cariad.auth import _website_authproxy

    src = inspect.getsource(_website_authproxy.WebsiteAuthProxyConnector.submit_otp)
    assert "if landed_status >= 400:" in src
    assert "AuthProxyUnavailableError(" in src
    # and the challenge-page landing keeps the auth class
    assert "AuthenticationError(" in src


# ── every language has the message ─────────────────────────────────────────
