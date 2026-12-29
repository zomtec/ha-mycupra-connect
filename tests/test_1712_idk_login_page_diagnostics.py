# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1712 — "no form fields found" did not say which page it had landed on.

The legacy signin-service parser raises when ``_csrf``, ``hmac`` *and*
``relayState`` are all missing, i.e. when the served page is not the classic
form at all. The old message named none of that: not the path, not the form
action, not the field names it did see. The one line that identifies the page
existed only at DEBUG level, so every report needed a second round of "please
turn on debug logging first" before anyone could tell which login variant VW had
served.

That matters right now because the dispatch treats a page as the Auth0 universal
login **only** when the landing URL contains ``/u/login``, while
``/v2/login/ui/*`` is demonstrably live (a reporter's wall at
``/v2/login/ui/terms-and-conditions``). A universal login served under that path
lands in the legacy parser and produces exactly this error.

**Redaction matters here more than usual.** These URLs carry ``code`` (the
authorization JWT), ``user_id`` (an account UUID), ``relayState`` and sometimes
``access_token`` in the query or fragment, and the hidden fields carry CSRF and
hmac *values*. The diagnostic must name the page and the field NAMES, and must
never carry a query string, a fragment or a single field value.
"""
from __future__ import annotations




# ---------------------------------------------------------------------------
# The token-exchange MESSAGE is #1712's own behaviour and stays here. The
# error-code READER it calls is shared across the auth modules and is covered
# in tests/test_oauth_error_code_unified.py, including every value shape seen
# in the archived captures.
# ---------------------------------------------------------------------------
def test_the_token_exchange_message_carries_the_code_when_present() -> None:
    from custom_components.mycupra_connect.cariad.auth.idk import _token_exchange_detail

    msg = _token_exchange_detail(400, '{"error":"invalid_client"}')
    assert "400" in msg and "invalid_client" in msg
    # And stays exactly as before when the body says nothing usable:
    body = "<html>oops</html>"
    assert _token_exchange_detail(400, body) == \
        f"Token exchange failed HTTP 400 (body {len(body)} chars)"
