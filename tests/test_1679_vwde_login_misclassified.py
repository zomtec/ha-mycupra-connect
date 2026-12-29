# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1679 (@Fishermanjb) + #1313 (@realynot) — "invalid credentials" for a login
that never failed on the credentials.

Both reporters: the vw.de channel says the email/password are wrong, while the
same pair signs in fine on volkswagen.de and reaches the e-mail-code step. One
hit it at setup on 4.9.0, the other on a re-login on the beta.

Cause: both config-flow drivers mapped EVERY ``AuthenticationError`` from the
connector to ``invalid_credentials``, although the connector itself distinguishes
the genuine 401 from a redirect loop, a dead SSO session, an unrecognised
challenge page and a 4xx carrying its own BFF code. #957 noticed this and added a
log line — the verdict the user sees stayed "your password is wrong".

Only the IDP's own 401 may claim that now; everything else gets
``website_login_failed``, whose text says explicitly that the password is not the
problem and points at the log.
"""
from __future__ import annotations


from custom_components.mycupra_connect.cariad.exceptions import (
    AuthenticationError,
    InvalidCredentialsError,
)


def test_invalid_credentials_is_an_authentication_error():
    # callers that catch the broad class must keep working
    assert issubclass(InvalidCredentialsError, AuthenticationError)


def test_only_a_401_raises_the_credential_error():
    """The connector's own classification: 401 is the one credential verdict."""
    import inspect

    from custom_components.mycupra_connect.cariad.auth import _website_authproxy as wap

    src = inspect.getsource(wap)
    # the credential-specific exception is raised exactly once, under the 401
    assert src.count("raise InvalidCredentialsError(") == 1
    i = src.index("raise InvalidCredentialsError(")
    guard = src.rindex("if landed_status == 401:", 0, i)
    assert i - guard < 600, "the 401 guard is no longer what gates it"
