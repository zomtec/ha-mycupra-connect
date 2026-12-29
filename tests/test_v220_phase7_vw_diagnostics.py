# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The number of active departure timers: field, description, gate and translations."""

from __future__ import annotations

import pytest


class TestModelFields:
    def test_departure_timer_enabled_count_default(self) -> None:
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="X")
        assert hasattr(d, "departure_timer_enabled_count")
        assert d.departure_timer_enabled_count is None

class TestEntityRegistration:

    def test_departure_count_sensor_described(self) -> None:
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        keys = {d.key for d in SENSOR_DESCRIPTIONS}
        assert "departure_timer_enabled_count" in keys

    def test_departure_count_sensor_phantom_gated(self) -> None:
        from custom_components.mycupra_connect.sensor import (
            _DATA_PRESENT_REQUIRED,
        )

        assert "departure_timer_enabled_count" in _DATA_PRESENT_REQUIRED


class TestTranslationCoverage:
    @pytest.mark.parametrize(
        "lang", ["en", "de", "cs", "sv", "fr", "nl", "es", "pl"]
    )
    def test_lang_has_sensor_key(self, lang: str) -> None:
        import json
        from pathlib import Path

        path = Path(f"custom_components/mycupra_connect/translations/{lang}.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "departure_timer_enabled_count" in data["entity"]["sensor"]
