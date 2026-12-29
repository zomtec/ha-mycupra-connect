# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.9.0 — Vehicle Data Scout + Error Reporter + Pipeline.

Three modules under test, each with its own class:

- ``_unexpected_keys``: detector + EXPECTED_KEYS table + masking
- ``_error_reporter``: ring buffer + redaction + record_error never raises
- ``_reporter_pipeline``: Markdown formatter + GitHub URL builder
  (the ``ensure_*_issue`` helpers touch HA registry — covered by an
  integration test that mocks ``ir.async_create_issue``).

Privacy is the most-important property here, so half the assertions are
"sensitive value X is NOT present in output Y".
"""

from __future__ import annotations

from unittest.mock import patch
import urllib.parse



# ─────────────────────────────────────────────────────────────────────────────
# _unexpected_keys
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# _error_reporter
# ─────────────────────────────────────────────────────────────────────────────


class TestErrorReporter:
    """Ring buffer + redaction + NEVER-raises guarantee."""

    def test_record_error_masks_sensitive_data(self):
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRingBuffer,
            record_error,
        )
        buf = ErrorRingBuffer()
        try:
            raise RuntimeError(
                "Failed for VIN WAUZZZ4G3MN012345 token "
                "eyJhbGc.eyJzdWI.aBcDef user 11111111-2222-3333-4444-555555555555 "
                "(prash@example.com)"
            )
        except RuntimeError as e:
            rec = record_error(buf, exception=e, brand="audi", vin="WAUZZZ4G3MN012345")

        msg = rec.message_masked
        # Sensitive substrings are GONE
        assert "WAUZZZ4G3MN012345" not in msg
        assert "aBcDef" not in msg
        assert "11111111-2222-3333-4444-555555555555" not in msg
        assert "prash@example.com" not in msg
        # Markers ARE present
        assert "[token]" in msg
        assert "[uuid]" in msg
        assert "***@***" in msg
        # VIN context preserved (last-6 only)
        assert rec.vin_masked == "***012345"
        assert rec.brand == "audi"
        assert rec.exception_type == "RuntimeError"

    def test_record_error_never_raises_on_failure(self):
        """``record_error`` MUST NOT raise even if buffer.append blows up."""
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRingBuffer,
            record_error,
        )

        class BoomBuffer(ErrorRingBuffer):
            def append(self, record):
                raise RuntimeError("buffer is on fire")

        buf = BoomBuffer()
        # Should not raise — fallback path swallows the buffer error
        rec = record_error(buf, exception=ValueError("x"), brand="skoda")
        assert rec is not None

    def test_serialise_for_diagnostics_is_json_safe(self):
        import json

        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRingBuffer,
            record_error,
            serialise_for_diagnostics,
        )

        buf = ErrorRingBuffer()
        try:
            raise ValueError("simple message")
        except ValueError as e:
            record_error(buf, exception=e, brand="vw_eu", endpoint="/v1/x")

        payload = serialise_for_diagnostics(buf)
        # round-trips through json without errors
        assert json.dumps(payload)
        assert payload[0]["brand"] == "vw_eu"
        assert payload[0]["endpoint"] == "/v1/x"


# ─────────────────────────────────────────────────────────────────────────────
# _reporter_pipeline
# ─────────────────────────────────────────────────────────────────────────────


class TestReporterPipeline:
    """Markdown formatters + GitHub URL builder + HA repair-issue glue."""

    def test_error_report_renders_traceback(self):
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRecord,
        )
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            build_error_report,
        )

        rec = ErrorRecord(
            timestamp="2026-04-29T10:00:00",
            brand="vw_eu",
            vin_masked="***ABC123",
            model_year=2025,
            firmware="ME3 1.5",
            exception_type="APIError",
            message_masked="HTTP 500 from /v1/foo",
            traceback_masked='File "x.py", line 1\n  raise APIError(...)',
            endpoint="/v1/foo",
        )
        body = build_error_report([rec], brand="vw_eu", integration_version="1.9.0")
        assert "Error Reporter" in body
        assert "APIError" in body
        assert "***ABC123" in body
        assert "/v1/foo" in body
        # Traceback is fenced
        assert "```" in body

    def test_github_issue_url_is_pre_filled(self):
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            github_issue_url,
        )

        url = github_issue_url(
            "[Vehicle Data Scout] 1 new field on skoda",
            "Body content here",
            labels=("vehicle-data-scout", "skoda"),
        )
        assert url.startswith(
            "https://github.com/zomtec/ha-mycupra-connect/issues/new?"
        )
        # Title, body, labels all present (URL-encoded)
        parsed = urllib.parse.parse_qs(url.split("?", 1)[1])
        assert parsed["title"][0].startswith("[Vehicle Data Scout]")
        assert parsed["body"][0] == "Body content here"
        assert parsed["labels"][0] == "vehicle-data-scout,skoda"

    def test_github_issue_url_truncates_long_body(self):
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            github_issue_url,
        )

        big_body = "X" * 10_000
        url = github_issue_url("title", big_body, body_max=500)
        # Truncation marker is present
        assert "truncated" in urllib.parse.unquote(url)
        # Total query length is bounded
        assert len(url) < 1500

    def test_github_issue_url_caps_the_ENCODED_length_on_dense_bodies(self):
        # A raw-length cap alone doesn't bound the encoded URL — a
        # traceback-heavy body inflates 2-3x under url-encoding (paths, carets,
        # newlines, brackets, spaces all → %XX). A 20-error acpp 401 report was
        # un-submittable this way. The encoded-length backstop must keep the
        # final URL under the ceiling regardless of content, at the default
        # body_max (no caller override).
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            _GITHUB_URL_MAX,
            github_issue_url,
        )

        # maximally-inflating content: nearly every char becomes %XX
        dense = "\n^^^^ /config/custom_components/mycupra_connect/ ()[]{}<> " * 400
        url = github_issue_url(
            "[Error Reporter] 20 recent error(s) on audi_acpp A5 Coupé TDI CR",
            dense,
            labels=("error-reporter", "audi_acpp"),
        )
        assert len(url) <= _GITHUB_URL_MAX
        assert "truncated" in urllib.parse.unquote(url)

    def test_ensure_error_reporter_issue_severity_is_error(self):
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRecord,
        )
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            ensure_error_reporter_issue,
        )
        import homeassistant.helpers.issue_registry as ir

        rec = ErrorRecord(
            timestamp="2026-04-29",
            brand="audi",
            vin_masked="",
            model_year=None,
            firmware=None,
            exception_type="X",
            message_masked="m",
            traceback_masked="",
        )
        with patch(
            "custom_components.mycupra_connect.cariad._reporter_pipeline.ir.async_create_issue"
        ) as mock_create:
            ensure_error_reporter_issue(
                hass=object(), entry_id="e", records=[rec], brand="audi",
            )
            kwargs = mock_create.call_args.kwargs
            # Errors get higher severity than unexpected keys
            assert kwargs["severity"] == ir.IssueSeverity.ERROR

    def test_error_report_includes_model_in_body(self):
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRecord,
        )
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            build_error_report,
        )

        rec = ErrorRecord(
            timestamp="2026-04-29T10:00:00",
            brand="vw_eu",
            vin_masked="***ABC123",
            model_year=2024,
            firmware=None,
            exception_type="APIError",
            message_masked="boom",
            traceback_masked="",
            model="ID.4",
        )
        # Report-level model (passed by ensure_*) shows in the context block
        body = build_error_report([rec], brand="vw_eu", model="ID.4")
        assert "- **Model:** `ID.4`" in body
        # Per-record model also rendered in the error section
        assert body.count("`ID.4`") >= 2

    def test_ensure_error_reporter_issue_model_in_title(self):
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRecord,
        )
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            ensure_error_reporter_issue,
        )

        rec = ErrorRecord(
            timestamp="2026-04-29",
            brand="vw_eu",
            vin_masked="",
            model_year=None,
            firmware=None,
            exception_type="X",
            message_masked="m",
            traceback_masked="",
            model="ID.4",
        )
        with patch(
            "custom_components.mycupra_connect.cariad._reporter_pipeline.ir.async_create_issue"
        ) as mock_create:
            ensure_error_reporter_issue(
                hass=object(),
                entry_id="e",
                records=[rec],
                brand="vw_eu",
                model="ID.4",
            )
            url = mock_create.call_args.kwargs["learn_more_url"]
            title = urllib.parse.parse_qs(url.split("?", 1)[1])["title"][0]
            assert title == "[Error Reporter] 1 recent error(s) on vw_eu ID.4"


class TestReporterVinPrivacy:
    """Regression guard: a VIN-shaped ``model`` must never leak into the
    Scout / Error Reporter issue title or body (the bug where Audi resolves
    ``model`` to the raw VIN and bypasses the last-6 masking convention).
    """

    # Real-world-shaped Audi VIN (17 chars, valid VIN charset, no I/O/Q).
    AUDI_VIN = "WAUZZZGE7RB000000"

    def test_safe_model_sanitization_rules(self):
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            _safe_model,
        )

        # VIN-shaped → omitted
        assert _safe_model(self.AUDI_VIN) is None
        # Equals the vehicle VIN (even if not 17 chars by some fluke) → omitted
        assert _safe_model("custom", vin="custom") is None
        # Empty / whitespace → omitted
        assert _safe_model("") is None
        assert _safe_model("   ") is None
        assert _safe_model(None) is None
        # Real friendly model name passes through (trimmed)
        assert _safe_model("ID.4") == "ID.4"
        assert _safe_model("  Golf GTE  ") == "Golf GTE"
        # A short model that merely contains digits is NOT a VIN → kept
        assert _safe_model("Q4 e-tron") == "Q4 e-tron"
        # Hardened (v2.15.4): a VIN with a suffix, or a lowercased VIN, is still
        # caught (search()+upper, not an uppercase-only fullmatch).
        assert _safe_model(f"{self.AUDI_VIN} Quattro") is None
        assert _safe_model(self.AUDI_VIN.lower()) is None

    def test_vin_like_model_omitted_from_error_report_title_and_body(self):
        from custom_components.mycupra_connect.cariad._error_reporter import (
            ErrorRecord,
        )
        from custom_components.mycupra_connect.cariad._reporter_pipeline import (
            build_error_report,
            ensure_error_reporter_issue,
        )

        rec = ErrorRecord(
            timestamp="2026-04-29",
            brand="audi",
            vin_masked="***026421",
            model_year=None,
            firmware=None,
            exception_type="APIError",
            message_masked="boom",
            traceback_masked="",
            model=self.AUDI_VIN,  # per-record model also VIN-shaped
        )
        # Direct body builder: per-record VIN-model must not render
        body = build_error_report([rec], brand="audi", model=self.AUDI_VIN)
        assert self.AUDI_VIN not in body
        assert "**Model:**" not in body
        # Masked tail is still allowed (consistent privacy convention)
        assert "***026421" in body

        with patch(
            "custom_components.mycupra_connect.cariad._reporter_pipeline.ir.async_create_issue"
        ) as mock_create:
            ensure_error_reporter_issue(
                hass=object(),
                entry_id="e",
                records=[rec],
                brand="audi",
                model=self.AUDI_VIN,
            )
            url = mock_create.call_args.kwargs["learn_more_url"]
            qs = urllib.parse.parse_qs(url.split("?", 1)[1])
            title = qs["title"][0]
            url_body = qs["body"][0]
            assert title == "[Error Reporter] 1 recent error(s) on audi"
            assert self.AUDI_VIN not in title
            assert self.AUDI_VIN not in url_body
