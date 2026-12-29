# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1378 (Škoda Elroq) + #1375 (Audi S6 TDI) — new EU Data Act portal fields the
Vehicle Data Scout surfaced: short-term average electric consumption and the
SCR/AdBlue engine-start counter. Both are now mapped onto their own sensors; the
trip-id metadata leaf is consumed so it stops re-reporting as undiscovered.
"""
from __future__ import annotations



def test_heading_has_a_sensor_entity() -> None:
    # v4.7.11 (#1378) — parsed since 4.7.6 but never surfaced; Scout policy says
    # every mapped value gets an entity (disabled by default is fine).
    from homeassistant.const import DEGREE

    from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

    descs = [d for d in SENSOR_DESCRIPTIONS if d.key == "heading"]
    assert len(descs) == 1
    desc = descs[0]
    assert desc.data_key == "heading"
    assert desc.native_unit_of_measurement == DEGREE
    assert desc.entity_registry_enabled_default is False
