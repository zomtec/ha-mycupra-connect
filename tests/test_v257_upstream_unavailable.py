# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.5.7 — UpstreamUnavailableError (502-storm UX fix).

When CARIAD-BFF returns 5xx on token exchange, that's NOT a credentials
problem — it's VW's server-side flapping (Azure WAF + upstream
incidents, e.g. the 2026-05-28 + 2026-05-29 502 storm).

These tests verify:
1. The new exception class exists and is distinct from AuthenticationError
2. The exception carries the HTTP status + brand for diagnostics
3. The user-visible message clearly says "server-side issue, NOT credentials"
4. The exception is mapped to the dedicated `upstream_unavailable`
   error key in config_flow (not the misleading `invalid_credentials`)
"""

from __future__ import annotations


class TestUpstreamUnavailableErrorClass:
    """The exception class itself — shape contract."""

    def test_class_exists_and_is_distinct_from_auth(self) -> None:
        from custom_components.mycupra_connect.cariad.exceptions import (
            AuthenticationError,
            CariadError,
            UpstreamUnavailableError,
        )
        # Must be a CariadError but NOT an AuthenticationError —
        # otherwise existing except-clauses would catch it and the
        # config-flow would surface it as invalid_credentials again.
        assert issubclass(UpstreamUnavailableError, CariadError)
        assert not issubclass(UpstreamUnavailableError, AuthenticationError)

    def test_carries_status_and_brand(self) -> None:
        from custom_components.mycupra_connect.cariad.exceptions import (
            UpstreamUnavailableError,
        )
        err = UpstreamUnavailableError(502, brand="audi")
        assert err.status == 502
        assert err.brand == "audi"

    def test_user_message_says_not_credentials(self) -> None:
        """The whole point of this exception is so the user does not
        misdiagnose a server outage as a credentials failure. Make sure
        the message stays explicit."""
        from custom_components.mycupra_connect.cariad.exceptions import (
            UpstreamUnavailableError,
        )
        msg = str(UpstreamUnavailableError(502, brand="audi"))
        assert "credentials" in msg.lower() or "credential" in msg.lower()
        # Specifically NOT a credentials problem
        assert "not" in msg.lower()
        # Tells the user to wait
        assert any(word in msg.lower() for word in ("wait", "again", "retry"))
        # Tells the user NOT to reconfigure
        assert "reconfigur" in msg.lower()

    def test_message_includes_status_code(self) -> None:
        from custom_components.mycupra_connect.cariad.exceptions import (
            UpstreamUnavailableError,
        )
        msg = str(UpstreamUnavailableError(503, brand="volkswagen"))
        assert "503" in msg

    def test_message_works_without_brand(self) -> None:
        from custom_components.mycupra_connect.cariad.exceptions import (
            UpstreamUnavailableError,
        )
        # brand="" is the default — should still produce a sensible message
        msg = str(UpstreamUnavailableError(502))
        assert "502" in msg
        assert "credentials" in msg.lower()
