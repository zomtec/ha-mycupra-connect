# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Base entity class for all MyCupra Connect entities."""

from __future__ import annotations
import logging
import time
from datetime import datetime, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .cariad.vehicle_cache import CARRIED_NEVER_TOO_LONG, carried_too_long
from .const import (
    COMPANION_NAME_TAG,
    COMPANION_NAV_MAX_AGE_S,
    DOMAIN,
    vehicle_unique_id,
)
from .coordinator import VagConnectCoordinator

_LOGGER = logging.getLogger(__name__)

# Added in Home Assistant 2025.x, so the hacs.json floor 2026.6.0 has it; on an
# older core the lookup gives None, and there no state can match it.
_UNLOAD_IN_PROGRESS = getattr(ConfigEntryState, "UNLOAD_IN_PROGRESS", None)


def _device_name(vehicle: dict, brand: str) -> str:
    """Return "{Brand} {Model}" or "{Brand} {VIN[-6:]}" as device name."""
    label = brand.title()
    model = (vehicle.get("model") or "").strip()
    if model and model.lower() not in ("vag vehicle", "unknown", ""):
        # CARIAD often returns the model with a redundant leading brand
        # ("Audi A4 Avant …"); ``label`` is already the brand, so strip that
        # prefix to avoid a doubled "Audi Audi A4 Avant …". Mirrors the model
        # handling in ``device_info`` (checks the display label and the raw
        # brand key, since the long name carries the display form "Audi").
        for prefix in (label, brand):
            if prefix and model.lower().startswith(prefix.lower() + " "):
                model = model[len(prefix) + 1:].strip()
                break
        return f"{label} {model}" if model else label
    vin = vehicle.get("vin", "")
    return f"{label} {vin[-6:]}" if vin else label


# Connection-status diagnostics that must stay AVAILABLE even when the vehicle
# poll is failing — otherwise the user is blinded to WHY the car went
# unavailable exactly when they need to read it (the whole car went dark, so did
# the "last reported", "data source", error-reporter and connectivity entities).
# Keyed by entity_description.key; custom classes set ``_stay_available_on_poll_failure``.
_CONNECTION_STATUS_KEYS = frozenset({
    "last_updated_at",
    "data_source_channel",
    "error_reporter_count",
})


class VagConnectEntity(CoordinatorEntity[VagConnectCoordinator]):
    """Base entity shared by all MyCupra Connect platforms.

    Parallel updates: the coordinator's background poll loop owns all API
    calls, so entity updates need no throttling. HA reads that from a
    MODULE-level ``PARALLEL_UPDATES = 0`` in each platform file (an entity
    attribute is a no-op), so it is declared there, not here.

    available: per-VIN — entity is unavailable when its vehicle's last poll
    failed, even if other vehicles in the same account succeeded.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: VagConnectCoordinator,
        vin: str,
        key: str,
    ) -> None:
        """Initialise entity."""
        super().__init__(coordinator)
        self._vin = vin
        self._key = key

        self._attr_unique_id = vehicle_unique_id(vin, key)

    @property
    def suggested_object_id(self) -> str | None:
        # Tag the entity ids HA derives (sensor.tiguan_adb_battery_level), not
        # the names.
        object_id = super().suggested_object_id
        return f"{COMPANION_NAME_TAG} {object_id}" if object_id else object_id

    @property
    def _vehicle(self) -> dict[str, Any]:
        """Current vehicle data dict."""
        data: dict[str, Any] = self.coordinator.data or {}
        result: dict[str, Any] = data.get(self._vin, {})
        return result

    @property
    def available(self) -> bool:
        """Per-VIN availability — falls back to coordinator default if unknown.

        Reflects the success of the last per-vehicle poll, so that a single
        failing vehicle does not affect entities for other vehicles in the
        same account.

        Connection-status diagnostics (``_CONNECTION_STATUS_KEYS`` / classes that
        set ``_stay_available_on_poll_failure``) stay available regardless of the
        poll outcome, so a car going unreachable doesn't also hide the very
        entities that explain why.
        """
        desc = getattr(self, "entity_description", None)
        if getattr(self, "_stay_available_on_poll_failure", False) or (
            desc is not None and getattr(desc, "key", "") in _CONNECTION_STATUS_KEYS
        ):
            return True
        if not super().available:
            # Connector-level failure (``last_update_success``). That is a
            # statement about the poll, not about this car: a single-vehicle
            # account hits it on any transient 5xx or timeout, and every
            # account hits it during a backend-wide outage. Returning here
            # made the coordinator's own two-stage tolerance unreachable for
            # exactly those cases, even though the poll-failure path promises
            # it (coordinator.py, "is_vehicle_available still tolerates this").
            # Fall through to that policy, but only when we actually hold a
            # last-known-good snapshot for this VIN, so a car that has never
            # polled successfully still reports unavailable as before.
            last_good = (
                getattr(self.coordinator, "vehicle_last_good_at", {}) or {}
            ).get(self._vin)
            if last_good is None:
                return False
        if not self.coordinator.is_vehicle_available(self._vin):
            return False
        read_at = self._companion_read_at
        if read_at is not None and time.time() - read_at >= COMPANION_NAV_MAX_AGE_S:
            return False
        return True

    # v1.25.0 PR-F: brand-aware "Open in App" deep-links for the
    # ``configuration_url`` button on the device page.
    _BRAND_PORTAL: dict[str, str] = {
        "volkswagen": "https://www.volkswagen.de/de/besitzer-und-nutzer.html",
        "cupra":      "https://www.cupraofficial.com/services/mycupra.html",
    }

    @property
    def device_info(self) -> DeviceInfo:
        """Return HA DeviceInfo keyed by VIN."""
        vehicle = self._vehicle
        brand = self.coordinator.entry.data.get("brand", "vag")
        name = _device_name(vehicle, brand)

        # ``manufacturer`` is already the brand, so strip a leading one from the
        # model.
        model = (vehicle.get("model") or "").strip()
        if model.lower().startswith(brand.lower() + " "):
            model = model[len(brand) + 1:].strip()

        return DeviceInfo(
            identifiers={(DOMAIN, self._vin)},
            name=name,
            model=model or brand.title(),
            manufacturer=vehicle.get("manufacturer") or brand.title(),
            serial_number=self._vin,
            configuration_url=self._BRAND_PORTAL.get(brand.lower()),
            suggested_area="Garage",
        )

    @property
    def _companion_read_at(self) -> float | None:
        """Oldest nav read backing this entity."""
        desc = getattr(self, "entity_description", None)
        key = str(getattr(desc, "data_key", None) or getattr(self, "_field", None)
                  or getattr(self, "_key", "") or "")
        keys = {
            "position": ("latitude", "longitude"),
            "climate": ("climatisation_active",),
            "charging_switch": ("is_charging",),
        }.get(key, (key.removesuffix("_set").replace("_switch", "_enabled"),))
        stamps = self._vehicle.get("companion_nav_read_at") or {}
        times = [stamps[k] for k in keys if k in stamps]
        return min(times) if times else None

    @property
    def _field_source(self) -> str | None:
        """Which read channel produced THIS entity's value.

        ``None`` when the field carries no value or the entity isn't backed by a
        data_key.
        """
        desc = getattr(self, "entity_description", None)
        key = getattr(desc, "data_key", None) if desc is not None else None
        if not key:
            return None
        sources = self._vehicle.get("field_sources")
        if not isinstance(sources, dict):
            return None
        source = sources.get(key)
        return source if isinstance(source, str) else None

    def _carried_attributes(self) -> dict[str, Any]:
        """#1917 — mark a value the last poll did not deliver but we still show.

        ``carried_since`` is the time of the poll in which the value started
        being carried (``field_carried_since``, set by ``reconcile``); it stays
        the same until a fresh value arrives, so it does not bloat the recorder.
        ``freshness_source`` reads "carried" then. The value itself is untouched.
        """
        desc = getattr(self, "entity_description", None)
        data_key = (getattr(desc, "data_key", "") if desc is not None else "") or ""
        carried = self._vehicle.get("field_carried_since")
        if not data_key or not isinstance(carried, dict):
            return {}
        since = carried.get(data_key)
        if not isinstance(since, str) or not since:
            return {}
        attrs: dict[str, Any] = {"freshness_source": "carried", "carried_since": since}
        # #1917 — carried_stale: kept for at least as long as "Data stale
        # after (hours)". The
        # value itself stays as it is. Not set for the fields that do not
        # change on their own, and not without a usable threshold.
        threshold = self._carried_threshold_s()
        if threshold is not None and data_key not in CARRIED_NEVER_TOO_LONG:
            attrs["carried_stale"] = data_key in carried_too_long(
                self._vehicle, threshold
            )
        return attrs

    def _carried_threshold_s(self) -> int | None:
        """#1917 — the coordinator's stale threshold in seconds, or None."""
        getter = getattr(self.coordinator, "_stale_threshold_s", None)
        if not callable(getter):
            return None
        try:
            value = getter()
        except Exception:  # noqa: BLE001
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value

    def _platform_attributes(self) -> dict[str, Any] | None:
        """Per-platform attributes, merged into ``extra_state_attributes``.

        Platforms override THIS, not ``extra_state_attributes``. That is the
        whole point of it existing — see the note there.
        """
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The reading's ``source`` plus the platform's own attributes.

        The base owns this property and calls ``_platform_attributes``, so a
        platform cannot drop the shared attributes by overriding it.
        """
        attrs: dict[str, Any] = {}

        source = self._field_source
        if source:
            # friendly channel name ("Car-Net"), not the raw token ("mbb").
            # _field_source stays the raw token for internal keying.
            from ._channel_labels import channel_display_name  # noqa: PLC0415
            attrs["source"] = channel_display_name(source)

        read_at = self._companion_read_at
        if read_at is not None:
            attrs["companion_read_at"] = datetime.fromtimestamp(read_at, tz=timezone.utc).isoformat()

        carried = self._carried_attributes()
        if carried:
            attrs.update(carried)

        own = self._platform_attributes()
        if own:
            attrs.update(own)

        return attrs or None


# v1.25.0 PR-C — Listener-Pattern helper. Adopts the volkswagencarnet
# PR #943 pattern (open as of audit 2026-05-08): platforms register
# a coordinator listener so vehicles that wake LATER (was asleep at
# HA startup) get their entities spawned mid-session, instead of
# users having to restart HA after the car wakes.
#
# Usage in a platform's `async_setup_entry`:
#
#     from .entity_base import register_dynamic_spawner
#
#     def _build_for_vin(vin, vehicle):
#         entities = []
#         for desc in MY_DESCRIPTIONS:
#             if desc.condition(vehicle):
#                 entities.append(MyEntity(coordinator, vin, desc))
#         return entities
#
#     register_dynamic_spawner(entry, coordinator, async_add_entities,
#                              _build_for_vin)
#
# Idempotent: each VIN is spawned exactly once. Safe to call without
# any vehicles in coordinator.vehicles yet (initial setup before first
# poll).
def register_dynamic_spawner(
    entry: Any,
    coordinator: VagConnectCoordinator,
    async_add_entities: Any,
    build_for_vin: Any,
) -> None:
    """Register a coordinator listener that spawns entities for new VINs.

    ``build_for_vin(vin: str, vehicle: dict) -> list[Entity]``
        Called once per VIN that hasn't been spawned yet. Return the
        list of entities to add for that VIN. Return an empty list if
        the vehicle isn't yet ready (no data) — listener will retry on
        next coordinator update.

    The set of "already-spawned" ENTITIES is tracked by unique_id in a closure,
    and the build is re-evaluated on every coordinator update — so an entity
    whose data only appears on a later poll (e.g. a sensor gated on data-present)
    still spawns the moment its value arrives, while entities already added are
    never duplicated. Initial pass runs synchronously so already-present entities
    spawn immediately instead of waiting for the first refresh.

    v2.15.0b3 — switched from per-VIN to per-unique_id tracking to support the
    "hide entities without data" gating, where build_for_vin may legitimately
    return a growing set for a VIN across polls as fields populate.
    """
    added: set[str] = set()

    def _spawn() -> None:
        # The entry's listeners outlive its unload, so data pushed meanwhile
        # must not add entities to the platform HA has just cleared.
        if entry.state is _UNLOAD_IN_PROGRESS:
            return
        new_entities: list[Any] = []
        for vin, vehicle in coordinator.vehicles.items():
            for ent in build_for_vin(vin, vehicle):
                uid = getattr(ent, "unique_id", None) or getattr(
                    ent, "_attr_unique_id", None
                )
                if not uid or uid in added:
                    continue
                new_entities.append(ent)
                added.add(uid)
        if new_entities:
            async_add_entities(new_entities)

    # Initial pass — vehicles already in coordinator data spawn immediately
    _spawn()
    # Listener pass — new vehicles or wake-ups spawn on the next poll
    entry.async_on_unload(coordinator.async_add_listener(_spawn))
