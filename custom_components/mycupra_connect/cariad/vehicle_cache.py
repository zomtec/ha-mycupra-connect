# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The last-known-good snapshot of a vehicle, kept per config entry.

An empty or failed read must never blank the dashboard, the recorded values must
survive a Home Assistant restart, and an implausible reading (an odometer that
goes backwards) must be rejected until real new data arrives.

This module is the pure reconcile/serialise logic; the coordinator owns the
``Store`` that reads and writes the snapshot in ``.storage``.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any, TypeGuard

VEHICLE_CACHE_VERSION = 1


def vehicle_cache_key(entry_id: str) -> str:
    """`.storage` key for an entry's last-known-good vehicle snapshot."""
    return f"mycupra_connect_vehicles_{entry_id}"


def account_identity_hash(identity: str | None) -> str | None:
    """Fingerprint of the VIN a cached snapshot belongs to, None without a VIN.

    The coordinator discards a snapshot whose stored fingerprint differs from the
    entry's current one (#1878). Only the fingerprint is stored, never the VIN.
    """
    norm = str(identity or "").strip().lower()
    if not norm:
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


# Slow telemetry: when a read omits the field but we hold a recorded value, keep
# the recorded one ("old but visible"). Volatile state (locks, charging, climate)
# is deliberately NOT here: a stale "unlocked" or "charging" reads as a fact, so
# those always reflect the latest read.
CARRY_FORWARD_FIELDS: frozenset[str] = frozenset(
    {
        "odometer_km",
        "battery_soc",
        "fuel_level",
        "range_km",
        "electric_range_km",
        "combustion_range_km",
        "adblue_range_km",
        "target_soc",
        "service_km",
        "oil_service_km",
        "service_due_in_days",
        "oil_service_due_in_days",
        # A read that cannot see the sync line, or a poll without a sync, must not
        # blank the app's sync time and the sync flow's last finding (#968).
        "companion_app_synced_at",
        "companion_request_state",
    }
)

# The parked position is carried as one group: a car that is not read again is
# still where it last was.
POSITION_FIELDS: tuple[str, ...] = ("latitude", "longitude")

# Bookkeeping whose age says nothing, see ``carried_too_long``.
CARRIED_NEVER_TOO_LONG: frozenset[str] = frozenset(
    {"companion_app_synced_at", "companion_request_state"}
)

# No read ever adds this many km; without the ceiling a single wrong high reading
# would stay forever, because the odometer never goes back (#2054).
ODOMETER_ABS_JUMP_KM = 50_000.0


def _parse_iso(raw: Any) -> datetime | None:
    """ISO-8601 text as an aware datetime, None when unparseable."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def carried_too_long(
    vehicle: dict[str, Any], threshold_s: float, now: datetime | None = None
) -> list[str]:
    """Fields kept from an earlier read for at least ``threshold_s`` (#1917).

    Sorted data keys from ``field_carried_since`` (set by ``reconcile``), without
    CARRIED_NEVER_TOO_LONG. Nothing changes a value; this only says which kept
    values are old.
    """
    marks = vehicle.get("field_carried_since")
    if not isinstance(marks, dict):
        return []
    now = now or datetime.now(tz=UTC)
    out: list[str] = []
    for key, raw in marks.items():
        since = _parse_iso(raw)
        if (
            key not in CARRIED_NEVER_TOO_LONG
            and since is not None
            and (now - since).total_seconds() >= threshold_s
        ):
            out.append(key)
    return sorted(out)


def strip_runtime(data: dict[str, Any]) -> dict[str, Any]:
    """Drop runtime-only keys (``_client``, ``_poll_failed``, ``_restored``, …).

    The rest is JSON-serialisable for the on-disk store.
    """
    return {k: v for k, v in data.items() if not str(k).startswith("_")}


def _is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _keep_plausible_odometer(
    merged: dict[str, Any], previous: dict[str, Any], notes: list[str]
) -> None:
    """Keep the recorded odometer when the new one is lower or absurdly higher."""
    new, old = merged.get("odometer_km"), previous.get("odometer_km")
    if not _is_number(new) or not _is_number(old):
        return
    if old <= new <= old + ODOMETER_ABS_JUMP_KM:
        return
    notes.append(f"odometer_km {old}->{new} is not plausible; kept {old}")
    merged["odometer_km"] = old


def _stop_finished_climate_time(data: dict[str, Any]) -> dict[str, Any]:
    """A climate run that reads off has no minutes left (#1231)."""
    if data.get("climatisation_active") is False and data.get("climate_remaining_time_min"):
        return {**data, "climate_remaining_time_min": 0}
    return data


def _keep_drivetrain(merged: dict[str, Any]) -> None:
    """Set the drivetrain flags a kept value still proves; never clear one (#1403)."""
    if any(merged.get(f) is not None for f in ("battery_soc", "electric_range_km", "charging_state")):
        merged["has_battery"] = True
    if any(merged.get(f) is not None for f in ("fuel_level", "combustion_range_km")):
        merged["has_combustion"] = True
    if merged.get("has_battery") and merged.get("has_combustion"):
        merged["is_hybrid"] = True


def _mark_carried(merged: dict[str, Any], fresh: dict[str, Any], previous: dict[str, Any]) -> None:
    """Note since when each value of an earlier read is being kept (#1917)."""
    known = previous.get("field_carried_since")
    if not isinstance(known, dict):
        known = {}
    now = datetime.now(tz=UTC).isoformat()
    since = {
        field: known.get(field) or now
        for field in CARRY_FORWARD_FIELDS
        if fresh.get(field) is None and previous.get(field) is not None
    }
    if since:
        merged["field_carried_since"] = since
    else:
        merged.pop("field_carried_since", None)


def _keep_nav_read_times(
    merged: dict[str, Any], fresh: dict[str, Any], previous: dict[str, Any]
) -> None:
    """A kept value keeps the time its detail screen was read."""
    recorded = previous.get("companion_nav_read_at") or {}
    if not recorded:
        return
    stamps = dict(merged.get("companion_nav_read_at") or {})
    for key, at in recorded.items():
        if key not in stamps and fresh.get(key) is None and merged.get(key) is not None:
            stamps[key] = at
    merged["companion_nav_read_at"] = stamps


def reconcile(
    previous: dict[str, Any] | None, fresh: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Merge a fresh read over the last-known-good snapshot.

    Returns ``(merged, notes)`` where ``notes`` are human-readable discrepancy
    lines for debug logging.
    """
    fresh = _stop_finished_climate_time(fresh)
    if not previous:
        return fresh, []
    merged = dict(fresh)
    notes: list[str] = []
    for field in CARRY_FORWARD_FIELDS:
        if merged.get(field) is None and previous.get(field) is not None:
            merged[field] = previous[field]
    if not merged.get("model") and previous.get("model"):
        merged["model"] = previous["model"]
    if all(merged.get(field) is None for field in POSITION_FIELDS):
        for field in POSITION_FIELDS:
            merged[field] = previous.get(field)
    _keep_plausible_odometer(merged, previous, notes)
    _keep_nav_read_times(merged, fresh, previous)
    _keep_drivetrain(merged)
    _mark_carried(merged, fresh, previous)
    return merged, notes
