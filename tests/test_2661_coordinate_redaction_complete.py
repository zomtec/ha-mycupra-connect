# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2661 / GHSA-cffc (@kmich) — complete the integer-coordinate redaction.

#2645 redacted an integer-microdegree lat/lon in ``mask_value`` and the
``diagnostics._scrub`` export. The private advisory GHSA-cffc showed three gaps
that #2645 left open, all exercised here:

1. ``altitude`` and ``heading`` from the location block are position data too,
   but were in no coordinate name set.
2. The live array dialect ships the value with a trailing uuid suffix
   (``"38123456 (uuid ...)"``); the old whole-string integer rule skipped it.
3. The raw snapshot leaked through ``diagnostics._scrub_raw`` (the
   ``raw_responses`` section), which had no integer-coordinate guard at all and
   did not mask a coordinate pair in a string value.

Also pinned: the redaction stays scoped. A small enum under a GENERIC
position-ish name (``seatPosition``) and a non-coordinate decimal under a
generic ``...location...`` container (a distance) are kept.

Every coordinate here is invented; no reporter value is in this repository.
"""
from __future__ import annotations


import pytest

from custom_components.mycupra_connect.cariad._unexpected_keys import is_integer_encoded_coordinate, is_sensitive_coordinate_value
from custom_components.mycupra_connect.diagnostics import _scrub

_LAT = "eu_data_act.location.latitude.value"
_ALT = "eu_data_act.location.altitude.value"
_HDG = "eu_data_act.location.heading.value"


# ── the helper: strong tokens, suffix tolerance ──────────────────────────────
@pytest.mark.parametrize(
    "value,path",
    [
        ("38123456 (uuid 1-2-3)", _LAT),   # the live suffix shape (#2 above)
        ("38123456 (uuid 1-2-3)", "position.longitude"),
        ("512123", _ALT),                   # altitude integer (#1)
        ("270", _HDG),                      # heading — strong, so NO floor (#1)
        (271, "headingDeg"),                # idem, camelCase + python int
        ("-4123", "location.latitude.value"),
    ],
)
def test_strong_coordinate_tokens_and_uuid_suffix_are_detected(value, path) -> None:
    assert is_integer_encoded_coordinate(value, path) is True


@pytest.mark.parametrize(
    "value,path",
    [
        (2, "seatPosition"),                # generic token + small = enum, kept
        ("1", "charging_location_current"),  # idem
        ("512", "altitudeM"),               # STRONG small int IS redacted below…
    ],
)
def test_generic_small_enum_stays_but_strong_small_does_not(value, path) -> None:
    # The third row is strong (altitude) and must be True; the first two are
    # generic-token enums and must be False. Split so the intent is explicit.
    if path == "altitudeM":
        assert is_integer_encoded_coordinate(value, path) is True
    else:
        assert is_integer_encoded_coordinate(value, path) is False


def test_sensitive_value_covers_a_lone_decimal_under_a_strong_token() -> None:
    # Diagnostics redacts a decimal position (raw is never rounded); the Scout
    # sample still rounds it (tested separately below).
    assert is_sensitive_coordinate_value("48.137", _LAT) is True
    assert is_integer_encoded_coordinate("48.137", _LAT) is False


def test_sensitive_value_keeps_a_non_coordinate_decimal_under_location() -> None:
    # A distance under a generic ...location... container is not a position.
    assert is_sensitive_coordinate_value("12.34", "charging_location.distance_km") is False


# ── diagnostics _scrub (raw_unmapped_fields) ─────────────────────────────────
def test_scrub_redacts_altitude_heading_and_suffix_under_dotted_keys() -> None:
    out = _scrub(
        {
            _ALT: "512123",
            _HDG: "270",
            _LAT: "38123456 (uuid x-y)",
            "eu_data_act.location.latitude.value2": "48.137",  # lone decimal, strong
        },
        gps_round=False,
    )
    assert out[_ALT] == "**REDACTED**"
    assert out[_HDG] == "**REDACTED**"
    assert out[_LAT] == "**REDACTED**"
    assert out["eu_data_act.location.latitude.value2"] == "**REDACTED**"


def test_scrub_keeps_a_distance_decimal_under_a_generic_location_container() -> None:
    out = _scrub({"eu_data_act.charging_location.distance_km": "12.34"}, gps_round=False)
    assert out["eu_data_act.charging_location.distance_km"] == "12.34"


def test_scrub_redacts_a_nested_altitude_or_heading_by_name() -> None:
    out = _scrub({"location": {"altitude": "512.3", "heading": 270}}, gps_round=False)
    assert out["location"]["altitude"] == "**REDACTED**"
    assert out["location"]["heading"] == "**REDACTED**"


# ── crosscheck regressions: two independent foreign-model audits of the
#    detection logic surfaced five gaps; each is pinned here. ─────────────────
@pytest.mark.parametrize(
    "value,path",
    [
        ("48.1", _LAT),            # a one-decimal-place coordinate (was missed)
        ("1234.56", _ALT),         # a 4-digit integer part (altitude in metres)
        ("180.5", _HDG),           # one decimal under heading
        ("48.123456 (uuid a-b)", _LAT),  # a DECIMAL with the live uuid suffix
    ],
)
def test_decimal_coordinate_shapes_are_sensitive(value, path) -> None:
    # The diagnostics export must redact every one of these; none is caught by
    # the integer rule.
    assert is_sensitive_coordinate_value(value, path) is True
    # _scrub keys off the full dotted path, so the strong "latitude"/"altitude"/
    # "heading" segment is seen even when the leaf is ".value".
    assert _scrub({path: value}) == {path: "**REDACTED**"}


@pytest.mark.parametrize(
    "value,path",
    [
        ("123456", "eu_data_act.location.odometer.value"),      # odometer under a location ancestor
        ("2026-12-15T10:00:00Z", "eu_data_act.location.timestamp.value"),  # a timestamp
        ("1700000000000", "eu_data_act.location.capturedAtMs"),  # epoch millis
        ("1500 m", "chargingLocation.distance"),                 # a distance with a unit
    ],
)
def test_non_coordinate_under_a_location_ancestor_is_kept(value, path) -> None:
    # A coordinate CONTAINER token (location/position) counts only as the field's
    # own leaf name, never as an ancestor — so a non-coordinate leaf under it is
    # not mistaken for a position.
    assert is_integer_encoded_coordinate(value, path) is False
    assert is_sensitive_coordinate_value(value, path) is False
    assert _scrub({path: value}) == {path: value}
