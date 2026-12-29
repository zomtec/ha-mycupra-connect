# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure helpers usable from both the API client layer and the HA layer."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Any

_LOGGER = logging.getLogger(__name__)


# #2096 — an own SoC capture time later than the poll by more than this is no
# evidence (a car clock that jumped ahead). Without the limit, one such time in
# the cache would refuse every later reading until the real time passed it.
# Shared by the EU Data Act parser and vehicle_cache.reconcile.
SOC_TS_FUTURE_MARGIN_S = 10 * 60


# ─────────────────────────────────────────────────────────────────────────────
# v1.10.1 — Defensive coding helpers (Issue #58, Phase 2).
#
# Three pure conversion helpers that NEVER raise. They're consumed by the
# brand parsers in places where a single malformed API value used to take
# down the whole vehicle's poll. The pattern documented in
# `skodaconnect/myskoda` issues #503 (CHARGING_INTERRUPTED), #207
# (NOT_ACTIVATED) and PR #565 (NO_UPDATE_AVAILABLE) — VAG ships new enum
# values without warning and integrations that don't tolerate them break
# overnight.
# ─────────────────────────────────────────────────────────────────────────────


def safe_float(value: Any, default: float | None = None) -> float | None:
    """Convert ``value`` to float or return ``default``. Never raises."""
    if value is None:
        return default
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except (OverflowError, ValueError):
            return default
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return default
        try:
            return float(stripped)
        except ValueError:
            # v1.20.2 — locale-comma fallback. Skoda has shipped
            # ``"21,5"`` (comma decimal, EU locale formatting) on EU
            # accounts at least once historically. v1.10.1 #58 docs
            # claimed safe_float handles this but the original code
            # only accepted dot-decimal — locale-comma silently
            # returned default. Try once more with comma → dot.
            if "," in stripped:
                try:
                    return float(stripped.replace(",", ".", 1))
                except ValueError:
                    return default
            return default
    return default


def json_safe_dict(obj: dict[str, Any]) -> dict[str, Any]:
    """v2.2.0 — Typed wrapper for ``json_safe`` when input + output are both dicts.

    Exists to satisfy mypy strict ``--warn-return-any`` at call sites
    that need ``dict[str, Any]`` rather than ``Any``. Most
    ``extra_state_attributes`` methods declare ``dict[str, Any] | None``
    return and need this typed shape.
    """
    result = json_safe(obj)
    assert isinstance(result, dict)
    return result


def json_safe(obj: Any) -> Any:
    """v2.2.0 — Recursively convert ``obj`` to a JSON-serialisable shape.

    Closes the bug-class that hit Skoda PR #1090: ``extra_state_attributes``
    silently broke MQTT statestream, recorder + REST API when an entity
    exposed a ``datetime``, ``dataclass`` instance, ``set`` or any other
    non-JSON-native Python type. HA's frontend renders the attribute as
    ``unknown`` and the recorder logs a TypeError every poll.

    Conversion rules:
    - ``datetime`` / ``date`` → ISO 8601 string (UTC-suffixed when tz-aware)
    - ``timedelta``           → total seconds (float)
    - ``set`` / ``frozenset`` → sorted ``list``
    - ``bytes`` / ``bytearray`` → ``utf-8`` string, or hex if decode fails
    - dataclass instance → recursive ``asdict`` then re-process
    - ``dict``            → keys coerced to str, values processed
    - ``list`` / ``tuple`` → recursively processed
    - Everything else (str/int/float/bool/None) → passed through

    Never raises. On any unexpected error, falls back to ``str(obj)`` so
    the entity still updates rather than going ``unknown``.

    Usage in entity classes::

        @property
        def extra_state_attributes(self) -> dict[str, Any] | None:
            attrs = {"last_seen_at": self._vehicle.get("last_seen_at"), ...}
            return json_safe_dict(attrs)  # use typed wrapper for mypy
    """
    import dataclasses  # noqa: PLC0415 — local to keep _util import-light
    from datetime import date, timedelta  # noqa: PLC0415

    try:
        if obj is None or isinstance(obj, (str, int, float, bool)):
            return obj
        if isinstance(obj, datetime):
            # datetime → ISO 8601 with tz-suffix preserved
            return obj.isoformat()
        if isinstance(obj, date):
            return obj.isoformat()
        if isinstance(obj, timedelta):
            return obj.total_seconds()
        if isinstance(obj, (set, frozenset)):
            return sorted(
                (json_safe(item) for item in obj),
                key=lambda x: str(x),
            )
        if isinstance(obj, (bytes, bytearray)):
            try:
                return bytes(obj).decode("utf-8")
            except UnicodeDecodeError:
                return bytes(obj).hex()
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return json_safe(dataclasses.asdict(obj))
        if isinstance(obj, dict):
            return {str(k): json_safe(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [json_safe(item) for item in obj]
        # Unknown type — fallback to repr-string so we never crash
        return str(obj)
    except Exception as exc:  # noqa: BLE001 — defensive guarantee
        # Class only, not exc_info — json_safe walks diagnostics objects that may
        # hold secrets; a serialization traceback must not surface their values.
        _LOGGER.debug(
            "json_safe: fallback for %s (%s)",
            type(obj).__name__, type(exc).__name__,
        )
        return str(obj)


def mask_vin(vin: str | None) -> str:
    """Return a privacy-safe VIN representation for logs and diagnostics.

    Keeps the last 6 characters (enough for support to disambiguate vehicles
    on a single account) and drops the rest. A VIN ties to registration,
    insurance and ownership records, so full VINs must never end up in
    GitHub issues, public diagnostics or third-party log forwarders.
    """
    if not vin:
        return "***"
    if len(vin) <= 6:
        return f"***{vin}"
    return f"***{vin[-6:]}"


def hash_vin(vin: str | None) -> str:
    """Stable, non-reversible name for a VIN, for use in a path or a URL.

    ``mask_vin`` above is for text a human reads. This is for a filename a
    machine builds, and that is a different job: the render-image cache
    directory is web-served and the file's URL is published as an entity
    attribute, so a filename is not a private place.

    Not a secret, and worth stating rather than implying: a VIN is structured,
    so a short digest of one could be brute-forced by somebody who already
    suspects a particular vehicle. What this defeats is reading the value
    straight off a path.

    ``cariad/dataset_archive.py`` made exactly this trade for its directory
    names, with the same reasoning, and the rule was never carried across to
    the image cache. This function is that rule in one place instead of two.
    """
    return hashlib.sha256((vin or "").encode("utf-8")).hexdigest()[:16]


def mask_email(value: str | None) -> str:
    """Return a privacy-safe account/email representation for logs.

    ``user@example.com`` → ``u***@***.com``; a value without an ``@`` is
    treated as an opaque username and reduced to ``u***``. The account
    identifier ties a log line to a real person, so it must never appear
    verbatim in logs or forwarded diagnostics (#709).
    """
    if not value:
        return "***"
    local, sep, domain = value.partition("@")
    if not sep or not local:
        return f"{value[:1]}***"
    tld = domain.rpartition(".")[2] if "." in domain else "***"
    return f"{local[:1]}***@***.{tld}"


# ─────────────────────────────────────────────────────────────────────────────

        # else: don't guess (could be CNG/LPG/H2 etc — wait for
        # explicit backend field or scout report)
    # neither flag set: insufficient signal, leave None


# ─────────────────────────────────────────────────────────────────────────────
# v2.8.0 — Brake service + preferred workshop helpers (Quick Win C).
#
# Two pure conversion helpers shared across brand parsers:
#
# 1. ``days_or_date_to_iso`` accepts the THREE shapes the CARIAD BFF + Skoda
#    mysmob + OLA backends ship for service due-dates:
#      - int / float "N" — N days from now (CARIAD BFF + Skoda)
#      - "2026-06-15" / "2026-06-15T08:30:00Z" — ISO 8601 (OLA + some Skoda)
#      - "15.06.2026" — EU dd.mm.yyyy (legacy SEAT/CUPRA OLA on some
#        firmwares + dealer-portal exports)
#    Returns a tz-aware ISO 8601 UTC string anchored at midnight when the
#    source was a day-offset, otherwise the source datetime passed through
#    normalised to UTC. None for any malformed input.
#
# 2. ``normalize_workshop_string`` trims + collapses whitespace + drops empty.
#    Backends ship workshop strings with stray double-spaces (city-zip
#    template glue) and trailing newlines (HTML scraper provenance). Pure
#    str.strip() leaves the internal mess; explicit collapsing keeps the
#    sensor state predictable.
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# v3.0.2 (#1104) — no-reading sentinels on charge/plug STATE strings.
#
# Every brand backend has a token that means "no reading right now" rather than
# an actual state, and each channel spells it differently: the EU Data Act
# portal ships ``CHARGE_TYPE_INVALID``, the CARIAD BFF a bare ``invalid``, and
# the BFF additionally uses ``unsupported`` for a capability the car lacks.
# Surfacing any of them writes a phantom state into Recorder — @Lagaff86's
# e-tron GT logged 90 ``invalid`` episodes, most of them a clean
# ``off -> invalid -> off`` while parked and not charging.
#
# The parsers used to screen these ad hoc: ``vw_eu`` did it for plug and
# climatisation state but not for charge type, ``_eu_data_act`` had its own set
# that was missing ``unsupported``, and Škoda / SEAT / CUPRA screened nothing.
# This is the single shared definition all of them now use.
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# v3.0.2 (#1122) — implausible odometer sentinels.
#
# A Golf 8 mHeV surfaced 429_496_729 km — that is 0xFFFFFFFF / 10, the uint32
# "no value" sentinel scaled by the odometer field's 0.1 km unit. The EU Data Act
# path already drops the RAW 4294967295 (its ``_GLOBAL_SENTINELS`` set), but not
# the /10-scaled form, and none of the brand-backend odometer paths (vw_eu BFF,
# vw.de authproxy, Škoda, SEAT/CUPRA, Porsche, VW NA) screened it at all — the
# same write-path trap as the #1104 charge sentinel. One shared guard now wraps
# every odometer write so the path the reading arrives on no longer matters.
# ─────────────────────────────────────────────────────────────────────────────

# No connected passenger or commercial vehicle reaches this; anything at or above
# it is a backend sentinel, not a reading. The uint sentinels that surface here
# sit 200×+ above it (0xFFFFFFFF/10 = 429_496_729, 0xFFFFFFFF = 4_294_967_295,
# INT32_MAX = 2_147_483_647), so the ceiling catches them all with enormous
# headroom for a genuine high-mileage taxi or van. The 0xFFFF/10 = 6553.5 case is
# a plausible reading and is deliberately NOT screened.
_ODOMETER_CEILING_KM = 2_000_000.0


def drop_odometer_sentinel(value: Any) -> Any:
    """``None`` when *value* is an implausible odometer sentinel, else *value*.

    Screens a reading at or above a 2,000,000 km ceiling (and any negative),
    which catches the uint32 "no value" sentinel and its 0.1-km-scaled form
    (429_496_729) that #1122 surfaced, without touching a value any real vehicle
    could report. Non-numeric or unparseable values pass through untouched so a
    caller can wrap a lookup whose type it does not control, and the ORIGINAL
    object (not a coerced float) is returned on success so callers keep their
    own int/str type.
    """
    if value is None:
        return None
    num = safe_float(value)
    if num is None:
        return value  # not a number we can judge — leave it to the caller
    if num < 0 or num >= _ODOMETER_CEILING_KM:
        return None
    return value


# #2054 / #2072 — odometer plausibility ceiling, shared by the ingest guard in
# ``vehicle_cache`` and the live-over-batch odometer rule in ``_channel_merge``
# (kept here so neither imports the other). Rationale at the guard in
# ``vehicle_cache`` (_odometer_jump_note): BURST absorbs one short-interval
# drive, RATE bounds a sustained gap, ABS is the catastrophic ceiling used by
# the ingest guard only when no elapsed time can be established.
ODOMETER_BURST_KM = 800.0
ODOMETER_RATE_KM_PER_DAY = 1500.0
ODOMETER_ABS_JUMP_KM = 50_000.0


def odometer_jump_ceiling_km(elapsed_days: float) -> float:
    """Largest odometer rise (km) that is plausible after *elapsed_days*."""
    return ODOMETER_BURST_KM + ODOMETER_RATE_KM_PER_DAY * elapsed_days
