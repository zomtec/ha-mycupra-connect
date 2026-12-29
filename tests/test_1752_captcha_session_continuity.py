# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1752 — a solved captcha has to go back into the SAME Auth0 transaction.

Auth0 binds a login transaction to a session cookie as well as to the ``state``
parameter. Our captcha resume re-entered ``_validate_credentials``, which built
a brand-new ``ClientSession`` with a brand-new empty jar, so every cookie the
tenant had set during the attempt that produced the captcha was gone by the
time the solved captcha was replayed: the right answer, delivered into a
session the tenant had never seen.

Grounded against the clients that work. Each of them keeps one session and one
jar alive across the captcha pause — evcc holds the jar on its login-session
struct for exactly this reason, and CJNE, openWB and the ioBroker adapter all
carry a single client for the whole flow. We were the only implementation
rebuilding it empty.

What travels is the JAR, not the session: it is plain memory with no socket
attached, so nothing stays open while the user reads the image. The first test
below pins that property on aiohttp itself, because the whole fix rests on it.
"""
from __future__ import annotations


import aiohttp
import pytest
from yarl import URL

from custom_components.mycupra_connect.cariad.exceptions import (
    PorscheCaptchaRequiredError,
)

_IDP = URL("https://identity.porsche.com/")
_IMG = "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="


# ── the property the whole fix rests on ─────────────────────────────────────


@pytest.mark.asyncio
async def test_a_cookie_jar_outlives_the_session_it_was_handed_to() -> None:
    """If aiohttp ever empties a jar on close, this fix is silently dead."""
    jar = aiohttp.CookieJar(unsafe=True)
    async with aiohttp.ClientSession(cookie_jar=jar) as session:
        session.cookie_jar.update_cookies({"auth0": "abc"}, response_url=_IDP)
    assert [c.key for c in jar] == ["auth0"]

    # ...and a fresh session handed the same jar starts with it populated
    async with aiohttp.ClientSession(cookie_jar=jar) as second:
        assert [c.key for c in second.cookie_jar] == ["auth0"]


# ── the jar leaves with the error ───────────────────────────────────────────


# ── the config flow carries it across the pause ─────────────────────────────


def test_the_error_defaults_to_no_jar_so_older_callers_still_work() -> None:
    err = PorscheCaptchaRequiredError(_IMG, "s", "v")
    assert err.cookie_jar is None
    assert err.resume is None
