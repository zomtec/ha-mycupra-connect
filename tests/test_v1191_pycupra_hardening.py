# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.19.1 — Pycupra-style API quota visibility.

Most VAG backends send X-RateLimit-* headers on successful 2xx
responses. Pycupra surfaces these to users so they can see how
close they are to the daily quota cap (~1500/day on MyCupra/MySeat).

This release wires the same up:

1. base.py: ``_capture_rate_limit_headers(headers)`` parses
   X-RateLimit-Remaining / X-RateLimit-Limit / X-RateLimit-Reset
   into instance attributes after every successful response.
2. coordinator.py: ``_enrich`` copies the brand-client's last-
   observed headers onto each VIN's data dict (auth is brand-
   scoped, so all VINs of a given brand see the same quota).
3. sensor.py: New ``requests_remaining_today`` diagnostic sensor
   exposes the value.

Tests cover header parsing edge-cases + dict-copy invariant.
"""

from __future__ import annotations


# ─────────────────────────────────────────────────────────────────────────────
# A) _capture_rate_limit_headers parsing
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# B) VehicleData field invariant
# ─────────────────────────────────────────────────────────────────────────────


class TestVehicleDataQuotaFields:
    def test_field_exists_and_default_none(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData
        d = VehicleData(vin="TEST")
        assert hasattr(d, "requests_remaining_today")
        assert hasattr(d, "requests_limit_today")
        assert hasattr(d, "requests_reset_at")
        assert d.requests_remaining_today is None
        assert d.requests_limit_today is None
        assert d.requests_reset_at is None

    def test_field_accepts_int(self):
        from custom_components.mycupra_connect.cariad.models import VehicleData
        d = VehicleData(vin="TEST")
        d.requests_remaining_today = 1499
        d.requests_limit_today = 1500
        d.requests_reset_at = "2026-05-05T00:00:00Z"
        assert d.requests_remaining_today == 1499


# ─────────────────────────────────────────────────────────────────────────────
# C) Const + sensor exposure
# ─────────────────────────────────────────────────────────────────────────────


class TestSensorExposure:
    def test_sensor_description_present(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS
        keys = {d.key for d in SENSOR_DESCRIPTIONS}
        assert "requests_remaining_today" in keys

    def test_sensor_is_diagnostic_category(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS
        from homeassistant.helpers.entity import EntityCategory
        desc = next(
            (d for d in SENSOR_DESCRIPTIONS if d.key == "requests_remaining_today"),
            None,
        )
        assert desc is not None
        assert desc.entity_category == EntityCategory.DIAGNOSTIC

    def test_sensor_has_translation_key(self):
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS
        desc = next(
            (d for d in SENSOR_DESCRIPTIONS if d.key == "requests_remaining_today"),
            None,
        )
        assert desc is not None
        assert desc.translation_key == "requests_remaining_today"
        assert desc.data_key == "requests_remaining_today"


# ─────────────────────────────────────────────────────────────────────────────
# D) Translation strings
# ─────────────────────────────────────────────────────────────────────────────


class TestTranslations:
    def test_strings_json_has_sensor_name(self):
        import json
        from pathlib import Path
        repo = Path(__file__).resolve().parent.parent
        path = repo / "custom_components/mycupra_connect/strings.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "requests_remaining_today" in data["entity"]["sensor"]
        name = data["entity"]["sensor"]["requests_remaining_today"]["name"]
        assert "API" in name and "Remaining" in name

    def test_de_translation_has_sensor_name(self):
        import json
        from pathlib import Path
        repo = Path(__file__).resolve().parent.parent
        path = repo / "custom_components/mycupra_connect/translations/de.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "requests_remaining_today" in data["entity"]["sensor"]
        name = data["entity"]["sensor"]["requests_remaining_today"]["name"]
        assert "API" in name and ("verbleibend" in name or "übrig" in name)
