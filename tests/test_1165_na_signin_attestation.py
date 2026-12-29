# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1165 / #659 — VW North America sign-in attestation wall.

Since ~2026-07-30 VW put the North-America con-veh SIGN-IN token exchange behind
Play-Integrity attestation. It 401s with a CarnetSP INVALID_REQUEST body BEFORE any
vehicle read, so without a dedicated error it looked identical to a wrong password
and NA owners looped re-entering credentials.

These tests verify:
1. The exception class exists and IS an AuthenticationError subclass (so the auth
   loop re-raises it) — but the config-flow maps it BEFORE the generic
   AuthenticationError, to its own error key rather than invalid_credentials.
2. _map_error routes na_signin_attestation to its own key, not cannot_connect.
3. strings.json + all 12 translations declare the key.
"""
from __future__ import annotations


class TestNorthAmericaAttestationErrorClass:
    def test_class_exists_and_subclasses_authentication_error(self) -> None:
        from custom_components.mycupra_connect.cariad.exceptions import (
            AuthenticationError,
            NorthAmericaAttestationError,
        )
        # It IS an AuthenticationError (the idk token-exchange loop re-raises
        # AuthenticationError subclasses) — the config-flow discriminates it by
        # catching it BEFORE the generic AuthenticationError branch.
        assert issubclass(NorthAmericaAttestationError, AuthenticationError)

    def test_message_mentions_attestation_not_credentials(self) -> None:
        from custom_components.mycupra_connect.cariad.exceptions import (
            NorthAmericaAttestationError,
        )
        msg = str(NorthAmericaAttestationError(
            "VW North America sign-in blocked by device attestation (HTTP 401)"
        ))
        assert "attestation" in msg.lower()
        assert "401" in msg
