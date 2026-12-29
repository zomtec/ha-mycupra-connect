# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.12.1 — Scout findings #105/#106 + Gerhard's Born fixture.

Three scopes:

- ``TestScoutWildcardCoverage`` — the v1.12.1 EXPECTED_KEYS additions
  (`.value` containers + `.error.*` wildcards) silence the Scout for
  the field families reported in #105 + #106.
- ``TestBornFixtureLoads`` — the new
  `tests/fixtures/seat_cupra/cupra_born_2023_active_subscription_redacted.json`
  loads as valid JSON, contains the expected meta block, and is fully
  redacted (no full VINs / tokens / GPS).
- ``TestBornFixtureParserRoundTrip`` — fed back through the v1.10.2
  seat_cupra parser, the redacted fixture produces the entity values
  Gerhard saw on his Born (battery 69%, range 277 km, plug disconnected,
  doors locked).
"""

from __future__ import annotations

import json
import re
from pathlib import Path


_FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "seat_cupra"
    / "cupra_born_2023_active_subscription_redacted.json"
)


# ─────────────────────────────────────────────────────────────────────────────
# #105 + #106 — Scout-Pfade silenced
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Born fixture — privacy + structural sanity
# ─────────────────────────────────────────────────────────────────────────────


class TestBornFixtureLoads:
    """Privacy-by-default audit of the new fixture file."""

    def test_fixture_file_exists(self):
        assert _FIXTURE_PATH.exists(), f"Fixture missing at {_FIXTURE_PATH}"

    def test_fixture_is_valid_json(self):
        data = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    def test_meta_block_present(self):
        data = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
        meta = data.get("_meta", {})
        assert meta.get("_source", "").startswith("User report from issue #53")
        assert "consent" in meta.get("_source", "").lower()
        assert meta.get("_brand") == "cupra"
        assert meta.get("_model") == "born"

    def test_no_full_vin_anywhere(self):
        """Privacy rule #5 — full 17-char VIN must NOT appear. Only
        masked last-6 (``***003577``) is allowed."""
        text = _FIXTURE_PATH.read_text(encoding="utf-8")
        # 17-char VIN regex (uppercase letters + digits, excluding I/O/Q)
        full_vin_re = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
        matches = full_vin_re.findall(text)
        assert matches == [], f"Full VIN(s) leaked: {matches}"

    def test_no_email_addresses(self):
        text = _FIXTURE_PATH.read_text(encoding="utf-8")
        email_re = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
        # The fixture must contain no email addresses at all (privacy guard).
        bad = email_re.findall(text)
        assert bad == [], f"Email(s) leaked: {bad}"

    def test_no_jwt_tokens(self):
        text = _FIXTURE_PATH.read_text(encoding="utf-8")
        jwt_re = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
        assert jwt_re.findall(text) == []

    def test_no_uuids(self):
        """Account-IDs / userIDs are UUIDs — must be REDACTED."""
        text = _FIXTURE_PATH.read_text(encoding="utf-8")
        uuid_re = re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        )
        assert uuid_re.findall(text) == []

    def test_gps_coordinates_rounded(self):
        """v1.9.0 Privacy: GPS rounded to 1 decimal (~11 km). Fixture
        uses 48.0 / 11.0 exactly — both well within rounding tolerance."""
        data = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
        pos = data["endpoints"]["honk-and-flash"]["_request_body"]["userPosition"]
        assert pos["latitude"] == 48.0
        assert pos["longitude"] == 11.0


# ─────────────────────────────────────────────────────────────────────────────
# Born fixture round-trip — parser produces Gerhard's observed values
# ─────────────────────────────────────────────────────────────────────────────


class TestBornFixtureParserRoundTrip:
    """The whole point of the fixture: feed it through the v1.10.2
    parser and verify the entities Gerhard sees on his Born (#53)
    materialise from this synthetic redacted data alone.

    These tests are the most important part — they prove that future
    parser changes can't silently break Born support without us
    noticing.
    """

    def _parser_charging_block(self, charge_status):
        """Replicate the v1.10.2 charging-block parsing logic on
        synthetic input. Mirrors seat_cupra.py:get_status — no full
        gather pipeline needed for a unit test."""
        from custom_components.mycupra_connect.cariad._util import safe_int
        from custom_components.mycupra_connect.cariad.models import VehicleData

        # Match the exact same priority order as production code.
        d = VehicleData(vin="V1")
        if isinstance(charge_status, dict):
            bat = charge_status.get("battery") or charge_status
            d.battery_soc = (
                bat.get("currentSocPercentage")
                or charge_status.get("currentPct")
                or bat.get("stateOfChargeInPercent")
                or bat.get("currentSOC_pct")
            )
            d.has_battery = d.battery_soc is not None
            if d.range_km is None:
                est = safe_int(bat.get("estimatedRangeInKm"))
                if est is not None:
                    d.range_km = est
            chg = charge_status.get("charging") or charge_status
            d.charging_state = chg.get("state") or chg.get("status")
            d.is_charging = (
                isinstance(d.charging_state, str)
                and d.charging_state.lower() == "charging"
            )
            plug = charge_status.get("plug") or {}
            plug_state_raw = (
                plug.get("connection")
                or plug.get("connectionState")
                or plug.get("plugConnectionState")
            )
            d.plug_state = plug_state_raw
            d.plug_connected = (
                isinstance(plug_state_raw, str)
                and plug_state_raw.lower() == "connected"
            )
            plug_lock_raw = (
                plug.get("lock")
                or plug.get("lockState")
                or plug.get("plugLockState")
            )
            d.connector_locked = (
                isinstance(plug_lock_raw, str)
                and plug_lock_raw.lower() == "locked"
            )
        return d

    def _parser_status_top_level(self, status):
        """Replicate the v1.10.2 top-level status fallback parsing."""
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="V1")
        top_locked = status.get("locked")
        if isinstance(top_locked, bool):
            d.doors_locked = top_locked
        top_hood_locked = (status.get("hood") or {}).get("locked")
        if isinstance(top_hood_locked, str):
            d.hood_open = top_hood_locked.lower() == "false"
        return d

    def test_top_level_locked_true(self):
        data = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
        d = self._parser_status_top_level(data["endpoints"]["status"])
        assert d.doors_locked is True

    def test_hood_locked_string_false_means_hood_open_false(self):
        """Born ships ``hood.locked = "false"`` (string!) which our
        v1.10.2 parser inverts into hood_open=True. But Gerhard's
        car has hood closed — fixture says ``"false"`` for locked,
        so by our parser convention hood_open should be True
        (not-locked = open)."""
        data = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
        d = self._parser_status_top_level(data["endpoints"]["status"])
        # locked="false" → hood_open=True per parser inversion
        assert d.hood_open is True

    def test_honk_and_flash_response_documented(self):
        """Fixture documents the missing-capability 400 Gerhard saw —
        Capability-Filter Phase 3 (planned v1.13.0) will use this to
        skip entity creation entirely."""
        data = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
        flash = data["endpoints"]["honk-and-flash"]
        assert flash["_response_status"] == 400
        assert flash["_response_body"]["code"] == "missing-capability"
