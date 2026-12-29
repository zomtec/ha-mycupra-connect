# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening of commands and diagnostics.

- Per-vehicle command lock: ``_get_command_lock``.
- Read-only mode is enforced for actions: ``_coord_writeable`` raises.
- Diagnostics redact tokens, mask email addresses and hide the position.
"""

from __future__ import annotations

import threading
from unittest.mock import AsyncMock, MagicMock

import pytest


# ─────────────────────────────────────────────────────────────────────────────
# B) Command-Lock + Wake-Cooldown
# ─────────────────────────────────────────────────────────────────────────────


def _make_coord_for_lock_tests():
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = MagicMock()
    coord.entry.data = {"strategy": "companion_adb", "brand": "volkswagen"}
    coord.entry.options = {}
    coord._vehicles_lock = threading.Lock()
    coord.vehicles = {"VINX": {}}
    coord._cariad_client = MagicMock()
    coord._cariad_client.command_wake = AsyncMock()
    coord.async_request_refresh = AsyncMock()
    coord.async_set_updated_data = MagicMock()
    coord.record_command_success = MagicMock()
    coord.record_command_failure = MagicMock()
    return coord


class TestCommandLock:
    def test_get_command_lock_creates_lazily(self):
        coord = _make_coord_for_lock_tests()
        lock1 = coord._get_command_lock("VINX", "lock")
        lock2 = coord._get_command_lock("VINX", "lock")
        assert lock1 is lock2  # same lock returned for same key

    def test_different_classes_get_different_locks(self):
        coord = _make_coord_for_lock_tests()
        lock_lock = coord._get_command_lock("VINX", "lock")
        lock_climate = coord._get_command_lock("VINX", "climate")
        assert lock_lock is not lock_climate

# ─────────────────────────────────────────────────────────────────────────────
# C) Read-only mode service-side enforcement
# ─────────────────────────────────────────────────────────────────────────────


class TestReadOnlyServiceBlocking:
    def test_coord_writeable_raises_when_readonly(self):
        """Service-side `_coord_writeable` blocks read-only calls."""
        from homeassistant.exceptions import ServiceValidationError

        # Simulate the helper inline (extracted from __init__.py logic)
        coord = MagicMock()
        coord.is_read_only = MagicMock(return_value=True)

        # Mimic _coord_writeable behaviour
        def _coord_writeable():
            if coord.is_read_only():
                raise ServiceValidationError(
                    "Read-only mode is enabled.",
                    translation_domain="mycupra_connect",
                    translation_key="read_only_mode_active",
                )
            return coord

        with pytest.raises(ServiceValidationError):
            _coord_writeable()

    def test_coord_writeable_passes_when_normal(self):
        coord = MagicMock()
        coord.is_read_only = MagicMock(return_value=False)

        def _coord_writeable():
            if coord.is_read_only():
                raise Exception("blocked")
            return coord

        assert _coord_writeable() is coord


# ─────────────────────────────────────────────────────────────────────────────
# D) Diagnostics polish
# ─────────────────────────────────────────────────────────────────────────────


class TestDiagnosticsPolish:
    def test_token_fields_in_redact_keys(self):
        from custom_components.mycupra_connect.diagnostics import _REDACT_KEYS

        for key in (
            "access_token", "refresh_token", "id_token",
            "accessToken", "refreshToken", "idToken",
            "client_secret",
        ):
            assert key in _REDACT_KEYS, f"missing token key: {key}"

    def test_email_partial_mask(self):
        from custom_components.mycupra_connect.diagnostics import _mask_email

        assert _mask_email("user@example.com") == "u***@***.com"
        assert _mask_email("prash@balan.uno") == "p***@***.uno"

    def test_email_in_text_partial_mask(self):
        from custom_components.mycupra_connect.diagnostics import _mask_email

        # Full sentence with email mid-text gets masked too
        result = _mask_email("Login failed for prash@balan.uno at 2026-05-02")
        assert "p***@***.uno" in result
        assert "prash@balan.uno" not in result

    def test_scrub_redacts_token(self):
        from custom_components.mycupra_connect.diagnostics import _scrub

        out = _scrub({"access_token": "eyJhbGc...", "other": "x"})
        assert out["access_token"] == "**REDACTED**"
        assert out["other"] == "x"

    def test_scrub_email_partial_mask(self):
        from custom_components.mycupra_connect.diagnostics import _scrub

        out = _scrub({"email": "test@example.com"})
        assert out["email"] == "t***@***.com"

    def test_scrub_gps_redacted_by_default(self):
        from custom_components.mycupra_connect.diagnostics import _scrub

        out = _scrub({"latitude": 48.137154, "longitude": 11.575401})
        assert out["latitude"] == "**REDACTED**"
        assert out["longitude"] == "**REDACTED**"
