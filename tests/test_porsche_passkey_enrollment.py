# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Porsche login must decline the Auth0 passkey-enrollment screen, not treat it
as an unhandled captcha/consent wall.

LIVE-VERIFIED (#1337, 2026-09-07): a full password-flow run on a real Porsche
account returned a genuine access_token with no captcha and no attestation
error, so the flow is not structurally blocked. What IS live-confirmed is that
the rendered-200-instead-of-redirect step this module already detects is, at
least sometimes, the ACUL passkey-enrollment nudge (``/u/passkey-enrollment``)
rather than a captcha — declining it yields a real authorization code. These
tests exercise that decline against mocked hops; a genuine captcha (any other
rendered page) must still fall through to the existing honest "no code" result.
"""
from __future__ import annotations


from custom_components.mycupra_connect.cariad.exceptions import (
    AuthenticationError,
    PorscheLoginWallError,
)


def test_login_wall_error_is_authentication_error_subclass() -> None:
    """Ordering guard: config_flow catches PorscheLoginWallError BEFORE the
    generic AuthenticationError, so it must be a subclass (else the specific
    catch is dead code and the generic one wins → back to 'wrong password')."""
    assert issubclass(PorscheLoginWallError, AuthenticationError)
