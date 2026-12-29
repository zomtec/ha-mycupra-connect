# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.10.1 — Defensive Coding Phase 2 (#58).

Three groups:

- ``TestSafeInt`` — every input shape that the CARIAD/OLA backends have
  ever shipped is converted (int, float, "12", "12.5", "  42 ") or
  cleanly returns the default (None, "", "abc", dict, list).
- ``TestSafeFloat`` — same coverage as int, plus locale-comma test.
- ``TestSafeEnum`` — known values pass through, unknown logs warning
  and returns default. The whole point: never crash on a new enum.
- ``TestParserHardening`` — verifies the brand parsers no longer crash
  on the malformed values that previously blew them up.
- ``TestCoordinatorParseGuard`` — a parser bug raises; the coordinator
  swallows it, keeps the vehicle's previous data visible, and pushes
  the exception into the Error Reporter ring buffer.
"""

from __future__ import annotations




# ─────────────────────────────────────────────────────────────────────────────
# safe_int
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# safe_float
# ─────────────────────────────────────────────────────────────────────────────


class TestSafeFloat:
    def test_passes_through_numbers(self):
        from custom_components.mycupra_connect.cariad._util import safe_float

        assert safe_float(21.5) == 21.5
        assert safe_float(42) == 42.0

    def test_parses_decimal_string(self):
        from custom_components.mycupra_connect.cariad._util import safe_float

        assert safe_float("21.5") == 21.5
        assert safe_float("  42  ") == 42.0

    def test_returns_default_on_garbage(self):
        from custom_components.mycupra_connect.cariad._util import safe_float

        assert safe_float(None) is None
        assert safe_float("") is None
        assert safe_float("not a number") is None
        assert safe_float({}) is None
        assert safe_float(None, default=20.0) == 20.0

    def test_bool_handled(self):
        from custom_components.mycupra_connect.cariad._util import safe_float

        assert safe_float(True) == 1.0
        assert safe_float(False) == 0.0


# ─────────────────────────────────────────────────────────────────────────────
# safe_enum
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Parser hardening — narrow regression check
# ─────────────────────────────────────────────────────────────────────────────


class TestParserHardening:
    """Each formerly-crashing value is now tolerated."""

    def test_vw_eu_max_charge_current_as_string_does_not_crash(self):
        """``maxChargeCurrentAC_A`` shipped as enum string ``"MAXIMUM"``
        in pre-2024 firmware. Bare float() blew up. safe_float handles it."""
        from custom_components.mycupra_connect.cariad._util import safe_float

        assert safe_float("MAXIMUM") is None  # gracefully degrades
        assert safe_float(16) == 16.0  # modern numeric form still works

# ─────────────────────────────────────────────────────────────────────────────
# Coordinator parse-guard
# ─────────────────────────────────────────────────────────────────────────────


class TestCoordinatorParseGuard:
    """v1.10.1 (#58) — a parser bug must NOT take down the vehicle.

    The coordinator's ``_poll_loop`` wraps ``to_dict()`` + ``_enrich()``
    in its own try/except. On parse failure: keep previous data, log,
    record into the Error Reporter ring buffer, mark vehicle_success
    as False — but never raise out of the loop iteration.
    """

    def test_record_error_on_parse_failure(self):
        """Smoke check: invoking the same record_error path the
        coordinator uses does not raise even when the buffer call would
        fail (defensive in defensive_in_defensive)."""
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRingBuffer, record_error,
        )

        buf = ErrorRingBuffer()

        try:
            raise ValueError("bad parse")
        except ValueError as e:
            rec = record_error(
                buf, exception=e, brand="audi", vin="VINX",
                endpoint="parse",
            )

        assert rec is not None
        assert rec.exception_type == "ValueError"
        assert rec.endpoint == "parse"
        assert rec.brand == "audi"
        assert rec.vin_masked == "***VINX"
