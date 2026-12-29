# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2204 — the Scout names a field's own content UUID, never a borrowed one.

Since #1100 a discovery row carries the content UUID of the point it came from.
Keys were recorded only for the generic names (``value``, ``state``, ``open`` …)
and every other name was looked up by its last segment. On a CUPRA Raval that
showed ``battery_level.value`` as ``80 (uuid 0ca40e18)``: 0ca40e18 is the range
point, the only point there named just ``value``, and the reporter read it as
the key of the battery field. ``battery_level.state`` got the keys of every
point named ``state`` the same way.

Keys are now recorded under the exact name a value is stored under, for every
named point, and looked up by that name only. A row names only the keys of the
points that sent the value it shows: a point whose value lost, by time or by the
#1088 majority, and a sibling attribute of the same name lend it nothing.
"""
from __future__ import annotations

import pytest


@pytest.mark.ha_required
def test_raw_api_fields_sensor_keeps_its_rows_out_of_the_recorder() -> None:
    """The live attribute stays; only its history is not written. Exactly
    ``fields`` is added, and only on this sensor."""
    from custom_components.mycupra_connect.sensor import (
        VagConnectSensor,
        VagRawApiFieldsSensor,
    )

    # The set Home Assistant hands to the recorder (helpers/entity.py).
    attr = "_Entity__combined_unrecorded_attributes"
    base = getattr(VagConnectSensor, attr)
    assert "fields" not in base
    assert getattr(VagRawApiFieldsSensor, attr) == base | {"fields"}


@pytest.mark.ha_required
def test_setup_builds_the_raw_api_fields_sensor_with_that_class() -> None:
    """Only the raw API fields sensor gets the class; a regular sensor built in
    the same setup keeps the plain one."""
    import asyncio
    from unittest.mock import MagicMock

    from custom_components.mycupra_connect.sensor import (
        VagConnectSensor,
        VagRawApiFieldsSensor,
        async_setup_entry,
    )

    vehicle = {
        "vin": "X", "has_battery": True, "has_combustion": False,
        "battery_soc": 55,
        "raw_unmapped_fields": {"some_new_field": "42"},
    }
    coord = MagicMock()
    coord.vehicles = {"X": vehicle}
    coord.data = coord.vehicles
    coord.is_read_only = MagicMock(return_value=False)
    coord.last_update_success = True
    coord.command_capability_supported = MagicMock(return_value=None)
    coord.async_add_listener = MagicMock(return_value=lambda: None)
    entry = MagicMock()
    entry.runtime_data = coord
    entry.options = {"hide_empty_entities": True}
    entry.data = {"brand": "skoda"}
    entry.async_on_unload = lambda x: None
    added: list = []
    asyncio.run(async_setup_entry(MagicMock(), entry, lambda e: added.extend(e)))
    raw = [e for e in added if e.entity_description.key == "raw_api_fields"]
    assert len(raw) == 1
    assert isinstance(raw[0], VagRawApiFieldsSensor)
    assert raw[0].extra_state_attributes == {"fields": {"some_new_field": "42"}}
    soc = [e for e in added if e.entity_description.key == "battery_soc"]
    assert len(soc) == 1 and type(soc[0]) is VagConnectSensor
    others = [e for e in added if e.entity_description.key != "raw_api_fields"]
    assert not any(isinstance(e, VagRawApiFieldsSensor) for e in others)
