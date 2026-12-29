# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Diagnostics for MyCupra Connect.

v1.13.0 (#62) — expanded redaction:
- Token fields (access_token / refresh_token / id_token) explicitly
  added to the keep-out list so future code paths that accidentally
  store tokens in entry.data (today they only live in coordinator
  in-memory cache) get caught.
- Email values get partial-mask format ``u***@***.com`` instead of
  bare ``**REDACTED**`` — keeps domain shape for context while
  hiding the local-part.
- GPS coordinates: opt-in toggle to keep them rounded to 1 decimal
  (~11 km bucket) instead of full removal. Default still removes
  for privacy-by-default; users who want better debug info can
  enable via the ``CONF_ENABLE_REVERSE_GEOCODING`` option (already
  signals "I'm OK with GPS being processed").
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .cariad._error_reporter import serialise_for_diagnostics
# v2.8.0 quick win D — reuse the Scout module's PII regexes (VIN / JWT
# / UUID) for the new parser-health ``last_error`` redactor. Email is
# handled by the partial-mask helper already defined below so we don't
# import that pattern here.
from .cariad._unexpected_keys import (
    _JWT_RE,
    _VIN_RE,
    is_sensitive_coordinate_value,
    mask_coordinate_pairs,
)
from .cariad._util import mask_vin
from .const import (
    CONF_ABRP_API_KEY,
    CONF_ABRP_USER_TOKEN,
    CONF_ADB_HOST,
    CONF_COMPANION_ADDON_TOKEN,
    CONF_COMPANION_AGENT_TOKEN,
    CONF_DRIVEPULSE_LINKS,
    CONF_ENABLE_REVERSE_GEOCODING,
    CONF_PASSWORD,
    CONF_SPIN,
    CONF_SPIN_BY_VIN,
    CONF_SPRITMONITOR,
    CONF_USERNAME,
    DOMAIN,
)
from .coordinator import VagConnectCoordinator

_REDACT_KEYS = frozenset({
    CONF_PASSWORD,
    CONF_SPIN,
    # v2.18.0 — the per-VIN S-PIN map (#759, shipped 2.17.5) is a
    # {VIN: S-PIN} dict. Without this it fell through to the generic dict
    # branch and got walked, emitting a real VIN as the key and the S-PIN
    # as a plaintext value into every diagnostics download — the same class
    # of leak the b11 note below documents fixing. Redact the whole map.
    CONF_SPIN_BY_VIN,
    # v2.18.0 — both ABRP credentials leaked in plaintext, despite the
    # options help text promising "Never logged".
    CONF_ABRP_API_KEY,
    CONF_ABRP_USER_TOKEN,
    # Spritmonitor.de charging log: the user's API token, and per VIN the
    # chosen Spritmonitor vehicle, whose label carries its number plate.
    # Redacted as one unit.
    CONF_SPRITMONITOR,
    CONF_USERNAME,
    "vin",
    # #923 (@Joassens, 5.8.0) — the vgql ``csid`` is the car's stable
    # Customer Service ID (cariad/models.py), an identifier of the same kind
    # as the VIN, and it reached the download in clear text.
    "csid",
    "address",
    "parking_address",
    # b7 (grounded audit P0-2a) — parking_address is redacted but its sibling
    # parking_city carried a CLEARTEXT city name straight into the diagnostics
    # download (the file owners attach to public GitHub issues). A plain city hits
    # only the generic string branch, which masks e-mail/VIN/latitude=&longitude=
    # but nothing matches a bare city name. myskoda treats the whole address block
    # as one PII unit for exactly this reason (their #477 was this leak class).
    # Redact it by key so it can't fall through regardless of the value form.
    "parking_city",
    # The two map renders of the parking position (OLA parkingposition supplies
    # them; the comment at their assignment calls them map URLs of the parking
    # location). Same family as parking_address and parking_city above, and the
    # only members of it that had no branch. Redacted by key, like the others,
    # because the generic string branch is not shaped for this value form.
    # Whether the URL encodes the position as numbers or as an opaque token is
    # not established — every sample in our fixtures is a bare "https://..." —
    # and redacting is the cheap side of that uncertainty. Pinned by
    # tests/test_diagnostics_parking_map_url.py, which also records why the
    # string branch does not cover it, so this entry is not removed as redundant.
    "parking_map_url_dark",
    "parking_map_url_light",
    "user_id",
    "account_id",
    # The preferred service workshop: name, street address and phone identify
    # a business near the owner's home, the same class as parking_address
    # above. The three flat sensor fields and the composite dict they are
    # split from (cariad/models.py) reached the download in cleartext. Only
    # diagnostics reads this set, so the sensors keep their values.
    "preferred_workshop",
    "preferred_workshop_name",
    "preferred_workshop_address",
    "preferred_workshop_phone",
    # D#1231 — the volkswagen.de profile block is personal: the number plate
    # identifies the car, the owner-chosen nickname is personal, and the render
    # image URLs encode the exact model/colour/config. A tester rightly had to
    # hand-mask these before attaching a diagnostics file, so redact them by
    # default. (Empty ones stay visibly empty via the _is_empty_value guard.)
    "license_plate",
    "vehicle_nickname",
    "image_urls",
    # #1832 — our own two other render-URL fields: the same content as
    # ``image_urls`` directly above, under different names, and with no branch
    # at all. ``render_url`` is the Skoda widget's ``vehicle.renderUrl``
    # (cariad/models.py:1153); ``composite_render_urls`` is the multi-angle
    # render map the coordinator builds at coordinator.py:7134
    # (cariad/models.py:1166) and then merges INTO ``image_urls`` — so the merge
    # target was masked while the source dict went out whole. ``to_dict`` is a
    # bare ``asdict`` (cariad/models.py:2450-2453) and the per-vehicle export
    # runs no field allowlist, so both reached the download complete; the #1310
    # string branch below masked the VIN inside them, never the URL itself.
    # Cost, stated rather than hidden: masking the dict whole takes its
    # viewPoint labels with it. That is the cost ``image_urls`` has always paid,
    # and matching it beats inventing a third behaviour for our own parsed
    # state. Pinned by tests/test_1832_render_url_spellings.py.
    "render_url",
    "composite_render_urls",
    # Companion: the VW app's charging-location labels are the owner's own
    # names for where the car habitually charges ("Home", a street, an
    # employer), the same class as parking_city and vehicle_nickname above.
    "charging_location_1_name",
    "charging_location_2_name",
    "charging_location_3_name",
    "charging_location_4_name",
    "charging_location_5_name",
    "charging_location_current",
    # #923 follow-up — the Skoda / SEAT / CUPRA charging PROFILE carries the
    # same class of label under a different name, and the comment above was
    # already the argument for registering it: it is the owner's own word for
    # where the car habitually charges. The per-profile twin lives inside the
    # ``charging_profiles`` list and is handled by _redact_charging_profiles,
    # because a bare ``name`` key cannot be registered here without redacting
    # every brand, device and entity name in the file.
    "active_charging_profile_name",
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

# v1.15.0 — query-string GPS scrubbing borrowed from
# ``skodaconnect/myskoda/anonymize.py``. URLs like
# ``/v1/maps/positions?latitude=48.13743&longitude=11.57549&radius=...``
# leak GPS in path-side query-strings that the dict-key based
# ``_scrub`` couldn't catch (lat/lon are inside a string value, not
# their own dict keys). Replaces with rounded-1-decimal in opt-in mode
# or full ``REDACTED`` in privacy-by-default mode.
_LOCATION_QS_RE = re.compile(
    r"(latitude=)(-?\d+\.?\d*)(&\s*longitude=)(-?\d+\.?\d*)",
    re.IGNORECASE,
)


def _mask_email(value: str) -> str:
    """Replace ``user@example.com`` → ``u***@***.com``."""
    return _EMAIL_RE.sub(lambda m: f"{m.group(1)}***@***.{m.group(3)}", value)


def _mask_location_qs(value: str, *, gps_round: bool = False) -> str:
    """v1.15.0 — scrub ``latitude=...&longitude=...`` from URL query strings.

    Borrowed pattern from ``skodaconnect/myskoda/anonymize.py``. Catches
    GPS leaked in path-side query-strings that the dict-key based
    ``_scrub`` doesn't see (e.g. error messages logging the failing URL).

    ``gps_round=True`` mode keeps the URL valid with ~11 km granularity
    so the receiving log is still useful; default mode replaces with
    ``REDACTED`` markers.
    """
    if "latitude=" not in value:
        return value

    def _replace(m: re.Match[str]) -> str:
        if gps_round:
            try:
                lat = round(float(m.group(2)), 1)
                lon = round(float(m.group(4)), 1)
                return f"{m.group(1)}{lat}{m.group(3)}{lon}"
            except (TypeError, ValueError):
                pass
        return f"{m.group(1)}REDACTED{m.group(3)}REDACTED"

    return _LOCATION_QS_RE.sub(_replace, value)


# v1.15.0 — stable-hash helper from ``skodaconnect/myskoda/anonymize.py``.
# Produces a deterministic SHA-256-based pseudonym so a repeat reporter
# can be cross-referenced ("oh that's the same user as last week's bug")
# without revealing their real ID. Truncated to 12 hex chars — enough
# entropy to disambiguate, short enough to read at a glance.
def _stable_hash(value: str, *, salt: str = "vag-connect-ha") -> str:
    """Return a 12-hex stable digest of *value*. Empty input → empty string."""
    if not value:
        return ""
    digest = hashlib.sha256(f"{salt}:{value}".encode("utf-8")).hexdigest()
    return digest[:12]


# v1.15.0 — keys that get a stable SHA-256 pseudonym instead of bare
# ``REDACTED``. Lets a repeat reporter be cross-referenced (e.g. "this
# is the same Skoda user as the previous bug ticket") without revealing
# their real ID. Pattern from ``skodaconnect/myskoda/anonymize.py``.
_HASH_KEYS = frozenset({
    "user_id",
    "userId",
    "account_id",
    "accountId",
})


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


def _redact_identifier_map(value: Any) -> Any:
    """Redact the values of a ``{VIN: identifier}`` map, keeping the masked keys.

    Keep the container (the number of cars stays useful) but redact each value.
    """
    if isinstance(value, dict):
        return {_mask_key(k): "**REDACTED**" for k in value}
    return "**REDACTED**"


# Every key name under which this integration writes a coordinate into its OWN
# output.
#
# #923 follow-up, measured 31.10.2026. The cookie-jar defect was a SHAPE
# problem: a list of objects whose inner key names are in no set. Generalising
# from it turned up a second one of exactly that shape, and this one had been
# emitting in the clear: ``coordinator.py`` flattens each Skoda / SEAT / CUPRA
# charging profile into ``{"name": ..., "location_lat": ..., "location_lon":
# ...}`` (:1346-1370), and the GPS branch below only ever matched the two
# spellings ``latitude`` / ``longitude``. So the coordinates of the place the
# car habitually charges - home, for most people - went into the download at
# two decimals, about a kilometre, in BOTH the default and the opt-in mode,
# while this module's own contract promises privacy-by-default removal.
#
# Verified by measurement, not by reading: a profile in the production shape
# through the real _scrub returned both coordinates and the owner's label
# unchanged, with a positive control confirming that bare ``latitude`` does get
# removed, so the branch itself was working and the names were the gap.
_GPS_KEYS = frozenset({
    "latitude",
    "longitude",
    "location_lat",
    "location_lon",
    # #2661 / GHSA-cffc (@kmich) — altitude and heading from the EU Data Act
    # location block are position data too (home elevation, direction of travel
    # at the last snapshot). Redacted by name so a nested {altitude:{value:..}}
    # is caught in both scrubbers; the flat dotted ``location.altitude.value``
    # key (leaf ``value``) is caught by is_sensitive_coordinate_value instead.
    "altitude",
    "heading",
})


_FIELD_META_KEYS = frozenset({
    "field_sources",
    "field_captured_ts",
    "field_captured_inherited",
    "field_source_leaf",
    "field_carried_since",
})


def _redact_charging_profiles(value: Any, *, gps_round: bool = False) -> Any:
    """Mask the owner's label on each charging profile, keep the rest.

    Same reasoning as the ``charging_location_N_name`` registrations: the label
    is the owner's own word for a place ("Home", an employer). It cannot be
    registered by key, because inside a profile it is spelled ``name`` and a
    global ``name`` rule would redact every brand, device and entity name in
    the file.

    Everything else in a profile is useful for triage and stays: the target
    SoC, the current limit, the counts. The coordinates are handled by the
    _GPS_KEYS branch once the recursion reaches them.
    """
    if not isinstance(value, list):
        return _scrub(value, gps_round=gps_round)
    out = []
    for item in value:
        if not isinstance(item, dict):
            out.append(_scrub(item, gps_round=gps_round))
            continue
        scrubbed = _scrub(item, gps_round=gps_round)
        if isinstance(scrubbed, dict) and "name" in scrubbed:
            # An empty label stays visibly empty, never a fake redaction -
            # same rule as the _REDACT_KEYS branch.
            scrubbed["name"] = (
                "**REDACTED**"
                if not _is_empty_value(item.get("name"))
                else item.get("name")
            )
        out.append(scrubbed)
    return out


def _scrub(value: Any, *, gps_round: bool = False) -> Any:
    """Recursively redact sensitive fields from diagnostics output.

    Args:
        value: any nested structure (dict / list / scalar)
        gps_round: when True, round latitude/longitude to 1 decimal
            instead of redacting completely. Default False
            (privacy-by-default per Hard Rule #18).
    """
    if isinstance(value, dict):
        scrubbed: dict[str, Any] = {}
        for k, v in value.items():
            if k in ("_client", "_vehicle"):
                continue
            # v3.0.1 — mask PII in the KEY too (a VIN can be a container key).
            sk = _mask_key(k)
            # #923 follow-up, measured 31.10.2026 — every rule below that keys
            # off a NAME was defeated by a dotted name, because the test is
            # exact equality on the whole key. That matters here specifically:
            # EU Data Act field names ARE dotted (the dictionary's own count is
            # 3206 of 7990), and an UNMAPPED portal field lands verbatim in
            # ``raw_unmapped_fields``, which this module emits. Measured, with
            # one marker per key: ``latitude``, ``access_token`` and ``user_id``
            # were handled, while ``parking_position.latitude``,
            # ``vehicle.parking.longitude``, ``settings.access_token``,
            # ``auth.tokens.refresh_token`` and ``vehicle.user_id`` all came
            # through in the clear. The value-PATTERN rules (e-mail, VIN, JWT)
            # were never affected — ``profile.email`` masked correctly — which
            # is exactly why this went unnoticed: the file looked redacted.
            #
            # So match the last segment as well. A dotted name whose leaf is a
            # registered one carries the same KIND of data as the bare name, so
            # treating them alike is the conservative direction; the opposite
            # choice is what shipped. ``sk`` keeps the full dotted spelling, so
            # a reader can still see which field was redacted.
            kl = k.rsplit(".", 1)[-1] if isinstance(k, str) and "." in k else k
            if kl in _HASH_KEYS and isinstance(v, str):
                # v1.15.0 — stable hash so repeat reporters cross-link
                # without leaking the real ID. Pattern from myskoda.
                scrubbed[sk] = f"sha256:{_stable_hash(v)}" if v else "**REDACTED**"
            elif kl in _REDACT_KEYS:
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
                # Privacy-by-default: full removal. Opt-in 1-decimal
                # rounding when user already opted into reverse-geocoding
                # (signals comfort with GPS processing).
                # #923 — an empty coordinate stays visibly empty, never a fake
                # redaction (see the _REDACT_KEYS note above).
                if _is_empty_value(v):
                    scrubbed[sk] = v
                elif gps_round and isinstance(v, (int, float)):
                    scrubbed[sk] = round(float(v), 1)
                else:
                    scrubbed[sk] = "**REDACTED**"
            elif is_sensitive_coordinate_value(v, k):
                # #2645 / #2661 (GHSA-cffc) — a coordinate under an array-dialect
                # dotted name _GPS_KEYS does not list, where the leaf is ``value``
                # and the coordinate token (location/latitude/…/altitude/heading)
                # is in the PARENT. Lands verbatim in ``raw_unmapped_fields``,
                # which this module emits. Covers the integer microdegree (incl. a
                # uuid suffix) and a lone decimal under a strong token — the value-
                # pattern rules below catch only a decimal PAIR. Scale unknown and
                # a raw capture is never rounded, so no gps_round variant.
                scrubbed[sk] = "**REDACTED**"
            elif k == CONF_DRIVEPULSE_LINKS:
                # A {VIN: device id} map: mask both, keep the number of links.
                scrubbed[sk] = _redact_identifier_map(v)
            elif k in _FIELD_META_KEYS and isinstance(v, dict):
                # #923 (@Joassens, 5.8.0) — per-field bookkeeping: the KEYS are
                # our own field names and the values a channel, a leaf name, a
                # time or a flag. The ``latitude`` key in ``field_sources`` is
                # not a coordinate, yet the _GPS_KEYS branch masked the channel
                # name behind it, so the file hid where the position came from.
                # The values still pass the string branch, which masks a VIN,
                # an e-mail or a coordinate pair by pattern.
                scrubbed[sk] = {
                    _mask_key(fk): _scrub(fv, gps_round=gps_round) for fk, fv in v.items()
                }
            elif k == "charging_profiles":
                # #923 follow-up — the per-profile label; the coordinates in the
                # same objects are caught by the _GPS_KEYS branch above.
                scrubbed[sk] = _redact_charging_profiles(v, gps_round=gps_round)
            else:
                scrubbed[sk] = _scrub(v, gps_round=gps_round)
        return scrubbed
    if isinstance(value, list):
        return [_scrub(v, gps_round=gps_round) for v in value]
    if isinstance(value, str):
        # v1.13.0 — catch emails embedded in free text (log lines, error
        # messages). v1.15.0 — also scrub query-string GPS leaks (e.g.
        # mysmob ``/v1/maps/positions?latitude=...&longitude=...`` URLs
        # that surface in error traces).
        masked = _mask_email(value)
        # #1310 (indigomejor) — a VIN can hide inside a string VALUE: the Škoda
        # widget render URL is ``.../widget-renders/<VIN>.png``. This branch
        # masked only email + GPS, so the full VIN leaked out of a URL that no
        # key-based branch above listed. Mask the VIN here too (VIN only — UUIDs
        # stay as structural grounding data, see _mask_key).
        # Re-checked for #1832, because the note that stood here overstated what
        # was masked: it said the raw camelCase ``renderUrl`` was masked, and
        # only the VIN INSIDE that value ever was — by this same regex in
        # ``_scrub_raw``. The key was in neither set, so the URL itself went out
        # whole in both sections. Both spellings are key-redacted as of #1832,
        # so for those two this branch is no longer what does the work; it stays
        # as the fallback for a URL under a key neither set lists, which is what
        # tests/test_1310_indigomejor_fixes.py measures.
        masked = _VIN_RE.sub(lambda m: mask_vin(m.group(0)), masked)
        # #1378 — a coordinate pair inside a string VALUE, under any key name.
        # ``_GPS_KEYS`` above is keyed on the field NAME, and the portal sends
        # the vehicle position under a name in neither set: ``persLocation``,
        # whose value is the string ``"[<lat>, <lon>]"``. Measured on the
        # unfixed scrubber, both ``persLocation`` and
        # ``eu_data_act.persLocation`` came through at six decimals in BOTH
        # modes, while ``latitude`` and ``parking_position.latitude`` were
        # handled correctly and the e-mail was masked — which is exactly why it
        # would go unnoticed: the file looks scrubbed. Same shape as the
        # dotted-name finding noted above, one step further: a name-keyed rule
        # only guards the names it already knows, and an UNMAPPED portal field
        # lands verbatim in ``raw_unmapped_fields``, which this module emits.
        # Keying on the VALUE holds for a field name nobody has seen yet.
        masked = mask_coordinate_pairs(
            masked, mode="round" if gps_round else "redact"
        )
        return _mask_location_qs(masked, gps_round=gps_round)
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics with VIN, GPS, credentials and other PII redacted.

    v1.13.0 (#62) — GPS rounding is opt-in: if the user already enabled
    ``CONF_ENABLE_REVERSE_GEOCODING`` they're comfortable with GPS
    processing for parking-address resolution, so the diagnostics
    surfaces 1-decimal-rounded coords (~11 km bucket — useful for
    debug, still privacy-safe). Otherwise full removal.
    """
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
            "config": _scrub(dict(entry.data), gps_round=False),
            "options": _scrub(dict(entry.options), gps_round=False),
        }

    # GPS-rounding opt-in — same signal as the reverse-geocoding toggle.
    gps_round = bool(
        entry.options.get(CONF_ENABLE_REVERSE_GEOCODING, False) is True
        or entry.data.get(CONF_ENABLE_REVERSE_GEOCODING, False) is True
    )

    config_diag = _scrub(dict(entry.data), gps_round=False)  # config never rounds
    options_diag = _scrub(dict(entry.options), gps_round=False)

    vehicles_diag: dict[str, Any] = {}
    for vin, vdata in coordinator.vehicles.items():
        vehicles_diag[mask_vin(vin)] = _scrub(vdata, gps_round=gps_round)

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
