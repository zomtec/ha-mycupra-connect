# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1655 + 9 — ``cycle_data_mileage``, the third trip-computer memory.

Ten reports from seven accounts (#1492 @4ndy-bo, #1592 + #1578 @iansyder8,
#1603 @checkner89, #1579 @DanyZdog93, #1655 @user222008, #1681/#1682/#1683
@Nicohlav, #1687 @Neurupp2) and the leaf is in NONE of the 6610 entries of the
official V6.0 portal catalogue, so it was held unmapped rather than given a
guessed unit. Two findings resolved it:

1. **It accumulates while driving.** @iansyder8 reported the same car twice on
   one day: 26432 at 14:25 UTC (#1578) and 26448 at 20:00 UTC (#1592). Not an
   index, not a status code, not a countdown.
2. **The catalogue documents its two siblings.** ``short_term_data_mileage`` and
   ``long_term_data_mileage`` — "Overall Mileage for short/long term trips",
   unit **km**, category "Trip Statistics". Both are already mapped in the
   parser with NO scale factor, so the third member of the ``*_data_mileage``
   scheme is read the same way. (The ``*_distance`` siblings are the 100 m ones
   — a different suffix; conflating them would be a factor-10 error, which is
   what the no-scaling test below pins.)

Still open, and the reason the entity is MEASUREMENT rather than
TOTAL_INCREASING: whether this memory can be reset in the car (asked in #1578).
"""
from __future__ import annotations

import glob
import json
import os


def test_it_is_carried_forward_like_its_lifetime_siblings() -> None:
    """The portal re-sends the whole trip block when it has one, so a poll that
    omits the block must not blank this to "unknown" — the #1310 reasoning that
    put the lifetime_* memories in the carry-forward set. Found missing by an
    adversarial review of this change."""
    from custom_components.mycupra_connect.cariad.vehicle_cache import (
        CARRY_FORWARD_FIELDS,
        MONOTONIC_INCREASING_FIELDS,
    )

    assert "cyclic_trip_distance_km" in CARRY_FORWARD_FIELDS
    # ...but NOT monotonic: if the memory turns out to be resettable, a genuine
    # reset has to win instead of being latched at the old high value.
    assert "cyclic_trip_distance_km" not in MONOTONIC_INCREASING_FIELDS


def test_the_sensor_is_measurement_until_the_reset_question_is_answered() -> None:
    """The sibling entities split exactly along "does it reset": the lifetime
    memory is TOTAL_INCREASING, the per-trip one is MEASUREMENT. We do not know
    which this is, and TOTAL_INCREASING would publish a statistics SUM that
    silently double-counts distance if the memory turns out to be resettable.
    Changing this to TOTAL_INCREASING should fail until #1578 is answered.
    """
    from homeassistant.components.sensor import (
        SensorDeviceClass,
        SensorStateClass,
    )
    from homeassistant.const import UnitOfLength

    from custom_components.mycupra_connect.sensor import (
        _DATA_PRESENT_REQUIRED,
        SENSOR_DESCRIPTIONS,
    )

    d = next(x for x in SENSOR_DESCRIPTIONS if x.key == "cyclic_trip_distance_km")
    assert d.data_key == "cyclic_trip_distance_km"
    assert d.native_unit_of_measurement == UnitOfLength.KILOMETERS
    assert d.device_class == SensorDeviceClass.DISTANCE
    assert d.state_class == SensorStateClass.MEASUREMENT
    # This used to assert entity_registry_enabled_default is False. That
    # caution was for a field nobody had seen on a real car yet; it has been
    # read on several since, and @fschulte2812 went looking for the entity
    # and could not find it. The presentation now matches its two siblings,
    # asserted for all three in test_1655_trip_memories_are_consistent.py.
    # portal-only leaf → gated, so no phantom "unknown" entity elsewhere
    assert "cyclic_trip_distance_km" in _DATA_PRESENT_REQUIRED


def test_the_entity_name_names_the_refuel_memory_in_every_language() -> None:
    """The name follows the manufacturer's OWN label for this memory ("From
    refuelling" / "All journeys between two fill-ups", from the app's decoded
    string resources, key family ``..._rts_cyclicTrips*``), independently
    identified by @DanyZdog93 from his dashboard. So every translation has to
    name the refuel/fill-up concept rather than the raw field name — a generic
    "cycle distance" would throw that grounding away.
    """
    base = os.path.join(
        os.path.dirname(__file__), "..", "custom_components", "mycupra_connect"
    )
    #: the refuel/fill-up word each language uses
    word = {
        "strings": "refuel", "en": "refuel", "de": "tanken", "nl": "tanken",
        "fr": "plein", "it": "rifornimento", "es": "repostaje",
        "cs": "tankov", "da": "optankning", "fi": "tankkauksesta",
        "nb": "fylling", "pl": "tankowania", "sv": "tankning",
    }
    files = [os.path.join(base, "strings.json")] + glob.glob(
        os.path.join(base, "translations", "*.json")
    )
    assert len(files) >= 13, files
    for f in files:
        with open(f, encoding="utf-8") as fh:
            sensor = json.load(fh)["entity"]["sensor"]
        lang = os.path.splitext(os.path.basename(f))[0]
        name = sensor["cyclic_trip_distance_km"]["name"]
        assert word[lang] in name.lower(), (f, name, word[lang])


def test_the_name_is_translated_everywhere() -> None:
    base = os.path.join(
        os.path.dirname(__file__), "..", "custom_components", "mycupra_connect"
    )
    files = [os.path.join(base, "strings.json")] + glob.glob(
        os.path.join(base, "translations", "*.json")
    )
    assert len(files) >= 13, files
    for f in files:
        with open(f, encoding="utf-8") as fh:
            sensor = json.load(fh)["entity"]["sensor"]
        assert "cyclic_trip_distance_km" in sensor, f
        name = sensor["cyclic_trip_distance_km"]["name"]
        assert isinstance(name, str) and name.strip(), f
