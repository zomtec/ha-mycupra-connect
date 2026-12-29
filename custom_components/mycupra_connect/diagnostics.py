# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Diagnostics for MyCupra Connect.

VIN, position, tokens, addresses of the phone and names of places are removed
before the file is written; e-mail addresses are masked.
"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .cariad._error_reporter import serialise_for_diagnostics
from .cariad._unexpected_keys import (
    _JWT_RE,
    _VIN_RE,
    is_sensitive_coordinate_value,
    mask_coordinate_pairs,
)
from .cariad._util import mask_vin
from .const import (
    CONF_ADB_HOST,
    CONF_COMPANION_ADDON_TOKEN,
    CONF_COMPANION_AGENT_TOKEN,
    DOMAIN,
)
from .coordinator import VagConnectCoordinator

_REDACT_KEYS = frozenset({
    "vin",
    "address",
    "user_id",
    "userId",
    "account_id",
    "accountId",
    # Companion: the VW app's charging-location labels are the owner's own
    # names for where the car habitually charges ("Home", a street, an
    # employer), so they are private.
    "charging_location_1_name",
    "charging_location_2_name",
    "charging_location_3_name",
    "charging_location_4_name",
    "charging_location_5_name",
    "charging_location_current",
    # v1.13.0 (#62) — explicit token field names. Defensive registration:
    # today these only live in coordinator's in-memory cache, but if a
    # future change adds them to entry.data they'll automatically
    # redact instead of leaking. Includes both snake_case (Python) and
    # camelCase (JSON) forms.
    "access_token",
    "refresh_token",
    "id_token",
    "accessToken",
    "refreshToken",
    "idToken",
    "id_token_hint",
    "client_secret",
    # Companion credentials and the phone/add-on LAN hostname or IP.
    CONF_COMPANION_AGENT_TOKEN,
    CONF_COMPANION_ADDON_TOKEN,
    CONF_ADB_HOST,
})


def _is_empty_value(v: Any) -> bool:
    """#923 — True for a value that carries no information worth masking.

    Redacting an empty field to ``**REDACTED**`` hides the fact that it was
    empty, so a reporter can't distinguish "no data" from "present but hidden".
    We treat ``None``, empty string and empty container as empty; ``0``/``False``
    are real values and are left to the normal redaction path.
    """
    return v is None or v == "" or v == [] or v == {}


# v1.13.0 (#62) — email partial-mask. Keeps domain TLD shape (e.g.
# ``.com``/``.de``) for debug context but redacts the local-part and
# domain name.
_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)@[A-Za-z0-9.-]+\.([A-Za-z]{2,})\b"
)


def _mask_email(value: str) -> str:
    """Replace ``user@example.com`` → ``u***@***.com``."""
    return _EMAIL_RE.sub(lambda m: f"{m.group(1)}***@***.{m.group(3)}", value)


def _mask_key(k: Any) -> Any:
    """Mask PII that appears as a dict KEY, not just as a value.

    v3.0.1 (#923, #1088) — some payloads key a container by the VIN itself
    (e.g. ``data_act_identifiers: {"<VIN>": {...}}``). The recursive scrubbers
    only ran the VIN/JWT regexes over string VALUES, so a VIN used as a key
    survived in plain text — two reporters had to hand-redact their download
    before posting. VIN + JWT are masked here; UUID keys are deliberately kept
    (they are structural grounding data, not PII).
    """
    if not isinstance(k, str):
        return k
    masked = _VIN_RE.sub(lambda m: mask_vin(m.group(0)), k)
    masked = _JWT_RE.sub("[token]", masked)
    return masked


# Every key name under which this integration writes a coordinate into its OWN
# output.
_GPS_KEYS = frozenset({
    "latitude",
    "longitude",
    # #2661 / GHSA-cffc (@kmich) — altitude and heading are position data too.
    "altitude",
    "heading",
})


_FIELD_META_KEYS = frozenset({
    "field_sources",
    "field_carried_since",
})


def _scrub(value: Any) -> Any:
    """Recursively redact sensitive fields from diagnostics output."""
    if isinstance(value, dict):
        scrubbed: dict[str, Any] = {}
        for k, v in value.items():
            if k in ("_client", "_vehicle"):
                continue
            # v3.0.1 — mask PII in the KEY too (a VIN can be a container key).
            sk = _mask_key(k)
            # #923 — a dotted name whose last segment is a registered one carries
            # the same kind of data as the bare name. ``sk`` keeps the full
            # spelling, so a reader can still see which field was redacted.
            kl = k.rsplit(".", 1)[-1] if isinstance(k, str) and "." in k else k
            if kl in _REDACT_KEYS:
                # #923 (@naked-head) — only mask when there is actually a value
                # to hide. Masking an empty field as "**REDACTED**" makes it
                # indistinguishable from a redacted *real* value, which misleads
                # triage: a reporter (or I) cannot tell "no position / no address"
                # from "present but hidden". Preserve empties so the diagnostic
                # stays truthful; ``field_sources`` then remains the honest signal.
                scrubbed[sk] = "**REDACTED**" if not _is_empty_value(v) else v
            elif kl == "email" and isinstance(v, str):
                # Partial mask preserves debug context.
                scrubbed[sk] = _mask_email(v)
            elif kl in _GPS_KEYS:
                # #923 — an empty coordinate stays visibly empty, never a fake
                # redaction (see the _REDACT_KEYS note above).
                scrubbed[sk] = v if _is_empty_value(v) else "**REDACTED**"
            elif is_sensitive_coordinate_value(v, k):
                # #2645 / #2661 (GHSA-cffc) — a coordinate under a name that
                # _GPS_KEYS does not list, for example ``location.latitude.value``.
                scrubbed[sk] = "**REDACTED**"
            elif k in _FIELD_META_KEYS and isinstance(v, dict):
                # #923 (@Joassens, 5.8.0) — per-field bookkeeping: the KEYS are
                # our own field names and the values a channel, a leaf name, a
                # time or a flag. The ``latitude`` key in ``field_sources`` is
                # not a coordinate, yet the _GPS_KEYS branch masked the channel
                # name behind it, so the file hid where the position came from.
                # The values still pass the string branch, which masks a VIN,
                # an e-mail or a coordinate pair by pattern.
                scrubbed[sk] = {
                    _mask_key(fk): _scrub(fv) for fk, fv in v.items()
                }
            else:
                scrubbed[sk] = _scrub(v)
        return scrubbed
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        # Private values inside free text (log lines, error messages).
        masked = _mask_email(value)
        # #1310 — a VIN can hide inside a string, for example in a URL.
        masked = _VIN_RE.sub(lambda m: mask_vin(m.group(0)), masked)
        # #1378 — a coordinate pair inside a string, under any key name.
        return mask_coordinate_pairs(masked)
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics with VIN, GPS, credentials and other PII redacted."""
    # b12 (#1340 @cyrano330) — on setup_error the entry never reached LOADED, so
    # entry.runtime_data is still None. Every coordinator.* deref below (first:
    # coordinator.vehicles.items()) would AttributeError → the diagnostics HTTP
    # view turns that into a 500, exactly when the download is most useful for
    # triaging a failed setup. Return the redacted config + a note instead.
    coordinator: VagConnectCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return {
            "note": (
                "Setup did not complete for this config entry: the coordinator "
                "(entry.runtime_data) is unavailable, so only the redacted config "
                "and options are included. See Settings > Devices & Services for "
                "the exact setup error / reauth prompt."
            ),
            "entry_state": str(getattr(entry, "state", "unknown")),
            "config": _scrub(dict(entry.data)),
            "options": _scrub(dict(entry.options)),
        }

    config_diag = _scrub(dict(entry.data))
    options_diag = _scrub(dict(entry.options))

    vehicles_diag: dict[str, Any] = {}
    for vin, vdata in coordinator.vehicles.items():
        vehicles_diag[mask_vin(vin)] = _scrub(vdata)

    # Error Reporter buffer. Already masked at the source.
    error_buffer = getattr(coordinator, "error_buffer", None)
    error_records = (
        serialise_for_diagnostics(error_buffer) if error_buffer is not None else []
    )

    return {
        "config": config_diag,
        "options": options_diag,
        "vehicles": vehicles_diag,
        "vehicle_count": len(coordinator.vehicles),
        "last_update_success": coordinator.last_update_success,
        "polling_active": coordinator.is_active,
        "error_buffer": error_records,
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device: DeviceEntry,
) -> dict[str, Any]:
    """Per-device (single-VIN) slice of the config-entry diagnostics.

    Lets a reporter share ONE car instead of the whole account. Built by slicing
    the already-redacted config-entry payload — identical redaction, no
    duplication. Only ``vehicles``, keyed by ``mask_vin(vin)``, is sliced.
    """
    full = await async_get_config_entry_diagnostics(hass, entry)

    vin = next((str(v) for d, v in device.identifiers if d == DOMAIN), None)
    # The options/settings device (number.py) shares the DOMAIN but is not a car.
    if not vin or vin.endswith("_settings"):
        return {
            "device_note": "non-vehicle device — no per-VIN slice",
            "config": full.get("config"),
            "options": full.get("options"),
        }

    masked = mask_vin(vin)  # the per-VIN diag sections are keyed by the masked VIN
    veh = full.get("vehicles", {})
    return {
        "device_vin_masked": masked,
        "config": full.get("config"),
        "options": full.get("options"),
        "vehicles": {masked: veh[masked]} if masked in veh else {},
        "vehicle_count": 1 if masked in veh else 0,
        "last_update_success": full.get("last_update_success"),
        "polling_active": full.get("polling_active"),
    }
