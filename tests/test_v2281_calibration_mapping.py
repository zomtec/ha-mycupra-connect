# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1020 — HV-battery calibration notifications reach entities.

The car asks its owner to run a battery calibration (a full charge, sometimes
at a named AC rate), escalates twice if it is ignored, and reports whether an
attempt failed and why. Every one of these fields is named AND described in
VW's own data dictionary, so nothing about the meaning is inferred here.

Reported by a Scout run carrying seventeen fields, of which this family was the
genuinely new part.
"""
from __future__ import annotations


_ATTRS = (
    "calibration_failure",
    "calibration_failure_reason",
    "calibration_need_detected",
    "calibration_request_method",
    "calibration_request_initial",
    "calibration_request_escalation_1",
    "calibration_request_escalation_2",
)


class TestEntitiesAndTranslations:
    def test_each_field_has_a_sensor(self) -> None:
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        keys = {d.key for d in SENSOR_DESCRIPTIONS}
        for attr in _ATTRS:
            assert attr in keys, f"no sensor for {attr}"

    def test_every_locale_names_them(self) -> None:
        """A leaked English name in a translated locale is a real defect."""
        import json
        import pathlib

        base = (
            pathlib.Path(__file__).resolve().parents[1]
            / "custom_components/mycupra_connect/translations"
        )
        for path in sorted(base.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            sensors = data.get("entity", {}).get("sensor", {})
            for attr in _ATTRS:
                assert attr in sensors, f"{path.name} missing {attr}"
                assert sensors[attr].get("name"), f"{path.name}:{attr} has no name"
