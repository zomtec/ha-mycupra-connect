# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ignition sensor: field, description, gate and translations."""

from __future__ import annotations

import pytest


class TestModelFields:
    """The 4 new dataclass fields exist with correct types."""

    def test_ignition_on_field_exists(self) -> None:
        from custom_components.mycupra_connect.cariad.models import VehicleData

        d = VehicleData(vin="X")
        assert hasattr(d, "ignition_on")
        assert d.ignition_on is None  # default

class TestEntityRegistration:
    """All 4 entities described + phantom-gated."""

    def test_ignition_on_binary_sensor_described(self) -> None:
        from custom_components.mycupra_connect.binary_sensor import (
            BINARY_DESCRIPTIONS,
        )

        keys = {d.key for d in BINARY_DESCRIPTIONS}
        assert "ignition_on" in keys

    def test_ignition_on_phantom_gated(self) -> None:
        from custom_components.mycupra_connect.binary_sensor import (
            _DATA_PRESENT_REQUIRED,
        )

        assert "ignition_on" in _DATA_PRESENT_REQUIRED

class TestTranslationCoverage:

    @pytest.mark.parametrize(
        "lang", ["en", "de", "cs", "sv", "fr", "nl", "es", "pl"]
    )
    def test_lang_has_ignition_on(self, lang: str) -> None:
        import json
        from pathlib import Path

        path = Path(f"custom_components/mycupra_connect/translations/{lang}.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "ignition_on" in data["entity"]["binary_sensor"]
