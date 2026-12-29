# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mask private values before they reach a report or the diagnostics.

VINs, e-mail addresses, tokens, user ids and coordinates are recognised by
their shape, whatever the name of the field they arrive in.
"""

from __future__ import annotations

import re
from typing import Any


# Patterns we always mask in sample values, regardless of field name.
# VINs are 17 chars alphanumeric; rough match is fine for redaction.
_VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
# Email addresses
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
# JWT-shaped tokens (3 base64 segments)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
# UUIDs (used for userIDs)
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
# #1378 — coordinates. The float branch of ``mask_value`` has rounded to 1
# decimal from the start, which is what the Scout report's own privacy footer
# promises its readers. The STRING branch never did, and the MEB portal ships
# the vehicle position AS A STRING: ``persLocation`` = ``"[<lat>, <lon>]"``,
# six decimals, around 0.1 m. So a reporter's parked position went into a
# public issue, had to be hand-redacted there and the original revision
# deleted. Measured on the unfixed masker: of nine shapes a coordinate arrives
# in, six kept full precision — every one of them a string.
#
# A PAIR is the safe thing to key on. A lone decimal could be anything a car
# reports (a timestamp's seconds, a consumption figure), but two
# coordinate-shaped numbers side by side, both inside real-world bounds, are a
# position. This covers the bracketed pair, a bare comma- or space-separated
# pair, a hemisphere-suffixed pair and a ``?q=lat,lon`` URL. Both integer parts
# are capped — two digits for latitude, three for longitude — so an odometer or
# a money pair cannot match, and the bounds are checked again before replacing.
_COORD_PAIR_RE = re.compile(
    r"(?<![\d.])(-?\d{1,2}\.\d{2,})"      # latitude-shaped
    r"\s*(?:([NnSs])\s*)?(?:[,;]|\s)\s*"  # separator, optional hemisphere
    r"(-?\d{1,3}\.\d{2,})"                # longitude-shaped
    r"(?:\s*([EeWw]))?(?![\d.])"
)
# #2661 (GHSA-cffc, @kmich) — coordinate tokens in two tiers.
# STRONG: a field whose path carries one of these IS a position component
# (latitude/longitude/altitude/heading) WHEREVER it appears — the live leak was
# the ANCESTOR in ``location.latitude.value`` — so its value is redacted at any
# magnitude. WEAK: a coordinate CONTAINER/indicator (location/position/gps/geo/
# coord) counts only when it is the field's OWN name (the leaf), floor-gated, so
# ``seatPosition: 2`` stays and a big integer under a ``...location...`` ANCESTOR
# (an odometer, a timestamp) is not mistaken for a position (crosscheck finding).
_COORD_STRONG_RE = re.compile(
    r"(?:^|[^a-z])(?:lat|latitude|lon|lng|longitude|altitude|heading)"
    r"(?:[^a-z]|$)",
    re.IGNORECASE,
)
_COORD_WEAK_RE = re.compile(
    r"(?:^|[^a-z])(?:location|position|gps|geo|coord\w*)(?:[^a-z]|$)",
    re.IGNORECASE,
)
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

# #2645 (@Olav-G) and #2661 / GHSA-cffc (@kmich) — the portal ships a position as
# INTEGER microdegrees (e.g. "48123456"), sometimes with a trailing uuid suffix
# ("48123456 (uuid ...)"), and also as a decimal. The maskers knew only a decimal
# PAIR, so a full-precision latitude/longitude/altitude/heading leaked into the
# public Scout report and both diagnostics sections. A leading-NUMBER match
# tolerates the uuid suffix and a unit; the scale is unknown, so a coordinate is
# redacted, not rounded.
_LEADING_NUM_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)(?:[^\d.].*)?$")
_COORD_INT_FLOOR = 1000


def _coord_leading_number(value: Any) -> tuple[str, bool] | None:
    """``(number_text, is_decimal)`` for the leading numeric token of *value*,
    tolerating a trailing non-numeric suffix (a uuid or a unit), else ``None``.
    ``"48123456 (uuid x)"`` → ``("48123456", False)``; ``"48.12 m"`` →
    ``("48.12", True)``; a ``bool`` → ``None`` (never a coordinate)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return (str(value), False)
    if isinstance(value, float):
        return (repr(value), True)
    if isinstance(value, str):
        m = _LEADING_NUM_RE.match(value)
        if m:
            tok = m.group(1)
            return (tok, "." in tok)
    return None


def _coord_kind(path_hint: str | None) -> str | None:
    """``"strong"`` if *path_hint* names a position component (lat/lon/altitude/
    heading) anywhere; ``"weak"`` if a coordinate container token (location/
    position/gps/geo/coord) is the field's own name (the leaf); else ``None``.
    Weak is leaf-only so a value under a ``...location...`` ANCESTOR whose own
    name is not a coordinate (an odometer, a timestamp) is not redacted."""
    if not path_hint:
        return None
    norm = _CAMEL_RE.sub("_", path_hint)
    if _COORD_STRONG_RE.search(norm):
        return "strong"
    leaf = norm.rsplit(".", 1)[-1]
    if _COORD_WEAK_RE.search(leaf):
        return "weak"
    return None


def is_integer_encoded_coordinate(value: Any, path_hint: str | None) -> bool:
    """True when *path_hint* names a coordinate field and *value* is an
    INTEGER-encoded coordinate (a Python ``int`` or a string whose leading run is
    an integer, tolerating a trailing uuid suffix). A decimal is handled by
    ``is_sensitive_coordinate_value`` (diagnostics) or the rounding path (Scout).

    A STRONG token (latitude/longitude/altitude/heading) is always a position and
    is redacted at any magnitude; a WEAK container token (leaf only) needs the
    value to clear ``_COORD_INT_FLOOR`` so a small enum/index is not a position."""
    kind = _coord_kind(path_hint)
    if kind is None:
        return False
    num = _coord_leading_number(value)
    if num is None or num[1]:  # no number, or a decimal (not integer-encoded)
        return False
    return True if kind == "strong" else abs(int(float(num[0]))) >= _COORD_INT_FLOOR


def is_sensitive_coordinate_value(value: Any, path_hint: str | None) -> bool:
    """Diagnostics-side coordinate test: the integer case above, OR a DECIMAL
    under any coordinate token. The diagnostics export redacts a decimal position
    where the Scout sample rounds it, because a raw capture is never rounded
    (#2661 / GHSA-cffc)."""
    if is_integer_encoded_coordinate(value, path_hint):
        return True
    if not isinstance(value, str):
        return False
    if _coord_kind(path_hint) is None:
        return False
    num = _coord_leading_number(value)
    return bool(num and num[1])


def mask_coordinate_pairs(text: str, *, mode: str = "round") -> str:
    """Round or redact every coordinate pair in ``text``.

    Only the two number substrings are swapped, so ``"[50.1, 4.4]"`` keeps its
    brackets and ``50.1N 4.4E`` keeps its letters — a reader can still tell WHAT
    the field was, just not where the car stood. Out-of-bounds matches are left
    alone: they are not a position, and a sample that happens to hold two
    decimals is worth more unrounded.

    ``mode="round"`` keeps one decimal (~11 km), which is what the Scout report
    promises its readers. ``mode="redact"`` replaces both numbers, for the
    diagnostics export, whose rule is removal by default.

    This lives here, next to the pattern, because the diagnostics scrubber needs
    the same rule under a different policy and a second copy of it would be the
    one that goes stale.
    """
    def _replace(m: re.Match[str]) -> str:
        lat_s, _ns, lon_s, _ew = m.groups()
        try:
            lat, lon = float(lat_s), float(lon_s)
        except ValueError:  # pragma: no cover — the pattern only matches numbers
            return m.group(0)
        if abs(lat) > 90 or abs(lon) > 180:
            return m.group(0)
        new_lat = f"{lat:.1f}" if mode == "round" else "REDACTED"
        new_lon = f"{lon:.1f}" if mode == "round" else "REDACTED"
        out = m.group(0).replace(lat_s, new_lat, 1)
        head, _, tail = out.rpartition(lon_s)
        return f"{head}{new_lon}{tail}"

    return _COORD_PAIR_RE.sub(_replace, text)


# SEAT and CUPRA share the OLA backend — same expected-keys table
