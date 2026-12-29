# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Binary sensors for MyCupra Connect — correct data keys from coordinator."""

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import VagConnectCoordinator
from .entity_base import VagConnectEntity, register_dynamic_spawner


@dataclass(frozen=True)
class VagBinarySensorDescription(BinarySensorEntityDescription):
    data_key: str = ""
    condition: str | None = None


BINARY_DESCRIPTIONS: tuple[VagBinarySensorDescription, ...] = (
    VagBinarySensorDescription(
        key="doors_locked",
        translation_key="doors_locked",
        data_key="doors_locked",
        device_class=BinarySensorDeviceClass.LOCK,
        icon="mdi:car-door-lock",
    ),
    # v2.4.1 — Scout Policy Compliance Audit T1 binary entities.
    # All disabled-by-default per the policy doc (opt-in for users
    # who actually need them). Climatisation zone-control, climate-
    # without-external-power flag, readiness deep-diagnostics.
    VagBinarySensorDescription(
        key="climate_without_external_power",
        translation_key="climate_without_external_power",
        data_key="climate_without_external_power",
        icon="mdi:car-battery",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    VagBinarySensorDescription(
        key="climate_zone_front_left",
        translation_key="climate_zone_front_left",
        data_key="climate_zone_front_left",
        icon="mdi:car-seat",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    VagBinarySensorDescription(
        key="climate_zone_front_right",
        translation_key="climate_zone_front_right",
        data_key="climate_zone_front_right",
        icon="mdi:car-seat",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    # v2.15.9 (#597 audi Scout) — selectivestatus rear-zone enable flags.
    VagBinarySensorDescription(
        key="climate_zone_rear_left",
        translation_key="climate_zone_rear_left",
        data_key="climate_zone_rear_left",
        icon="mdi:car-seat",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    VagBinarySensorDescription(
        key="climate_zone_rear_right",
        translation_key="climate_zone_rear_right",
        data_key="climate_zone_rear_right",
        icon="mdi:car-seat",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    VagBinarySensorDescription(
        key="plug_connected",
        translation_key="plug_connected",
        data_key="plug_connected",
        device_class=BinarySensorDeviceClass.PLUG,
        icon="mdi:power-plug",
        condition="electric",
    ),
    VagBinarySensorDescription(
        key="is_charging",
        translation_key="is_charging",
        data_key="is_charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        icon="mdi:battery-charging",
        condition="electric",
    ),
    VagBinarySensorDescription(
        key="climatisation_active",
        translation_key="climatisation_active",
        data_key="climatisation_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:thermometer",
    ),
    VagBinarySensorDescription(
        key="warning_active",
        translation_key="warning_active",
        data_key="warning_active",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:alert-circle",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

_NEW_BINARY: tuple[VagBinarySensorDescription, ...] = (
    VagBinarySensorDescription(
        key="window_heating_front",
        translation_key="window_heating_front",
        data_key="window_heating_front",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:car-windshield",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Battery care of the HV battery, a switch in the My CUPRA app. No preset
    # reads it yet.
    VagBinarySensorDescription(
        key="battery_care_enabled",
        translation_key="battery_care_enabled",
        data_key="battery_care_enabled",
        icon="mdi:battery-heart-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="auto_unlock_when_charged",
        translation_key="auto_unlock_when_charged",
        data_key="auto_unlock_when_charged",
        icon="mdi:lock-open-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="climate_at_unlock",
        translation_key="climate_at_unlock",
        data_key="climate_at_unlock",
        icon="mdi:car-electric",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="window_heating_enabled",
        translation_key="window_heating_enabled",
        data_key="window_heating_enabled",
        icon="mdi:car-defrost-front",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # v2.2.0 Phase 7 PR #1 — Skoda-only ignition state (`readiness.
    # ignitionOn`). Useful for "lock when ignition off" automations.
    VagBinarySensorDescription(
        key="ignition_on",
        translation_key="ignition_on",
        data_key="ignition_on",
        icon="mdi:key-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # v2.0.0 (Big-Bang) — read-only ``enabled`` binary_sensors for the
    # Companion only — charging locations, in the app's list order.
    VagBinarySensorDescription(
        key="charging_location_1_active",
        translation_key="charging_location_1_active",
        data_key="charging_location_1_active",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_1_reduced_ac_current",
        translation_key="charging_location_1_reduced_ac_current",
        data_key="charging_location_1_reduced_ac_current",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_1_auto_release_connector",
        translation_key="charging_location_1_auto_release_connector",
        data_key="charging_location_1_auto_release_connector",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_1_timer_1_enabled",
        translation_key="charging_location_1_timer_1_enabled",
        data_key="charging_location_1_timer_1_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_1_timer_2_enabled",
        translation_key="charging_location_1_timer_2_enabled",
        data_key="charging_location_1_timer_2_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_1_timer_3_enabled",
        translation_key="charging_location_1_timer_3_enabled",
        data_key="charging_location_1_timer_3_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_2_active",
        translation_key="charging_location_2_active",
        data_key="charging_location_2_active",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_2_reduced_ac_current",
        translation_key="charging_location_2_reduced_ac_current",
        data_key="charging_location_2_reduced_ac_current",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_2_auto_release_connector",
        translation_key="charging_location_2_auto_release_connector",
        data_key="charging_location_2_auto_release_connector",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_2_timer_1_enabled",
        translation_key="charging_location_2_timer_1_enabled",
        data_key="charging_location_2_timer_1_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_2_timer_2_enabled",
        translation_key="charging_location_2_timer_2_enabled",
        data_key="charging_location_2_timer_2_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_2_timer_3_enabled",
        translation_key="charging_location_2_timer_3_enabled",
        data_key="charging_location_2_timer_3_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_3_active",
        translation_key="charging_location_3_active",
        data_key="charging_location_3_active",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_3_reduced_ac_current",
        translation_key="charging_location_3_reduced_ac_current",
        data_key="charging_location_3_reduced_ac_current",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_3_auto_release_connector",
        translation_key="charging_location_3_auto_release_connector",
        data_key="charging_location_3_auto_release_connector",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_3_timer_1_enabled",
        translation_key="charging_location_3_timer_1_enabled",
        data_key="charging_location_3_timer_1_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_3_timer_2_enabled",
        translation_key="charging_location_3_timer_2_enabled",
        data_key="charging_location_3_timer_2_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_3_timer_3_enabled",
        translation_key="charging_location_3_timer_3_enabled",
        data_key="charging_location_3_timer_3_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_4_active",
        translation_key="charging_location_4_active",
        data_key="charging_location_4_active",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_4_reduced_ac_current",
        translation_key="charging_location_4_reduced_ac_current",
        data_key="charging_location_4_reduced_ac_current",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_4_auto_release_connector",
        translation_key="charging_location_4_auto_release_connector",
        data_key="charging_location_4_auto_release_connector",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_4_timer_1_enabled",
        translation_key="charging_location_4_timer_1_enabled",
        data_key="charging_location_4_timer_1_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_4_timer_2_enabled",
        translation_key="charging_location_4_timer_2_enabled",
        data_key="charging_location_4_timer_2_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_4_timer_3_enabled",
        translation_key="charging_location_4_timer_3_enabled",
        data_key="charging_location_4_timer_3_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_5_active",
        translation_key="charging_location_5_active",
        data_key="charging_location_5_active",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_5_reduced_ac_current",
        translation_key="charging_location_5_reduced_ac_current",
        data_key="charging_location_5_reduced_ac_current",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_5_auto_release_connector",
        translation_key="charging_location_5_auto_release_connector",
        data_key="charging_location_5_auto_release_connector",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_5_timer_1_enabled",
        translation_key="charging_location_5_timer_1_enabled",
        data_key="charging_location_5_timer_1_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_5_timer_2_enabled",
        translation_key="charging_location_5_timer_2_enabled",
        data_key="charging_location_5_timer_2_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="charging_location_5_timer_3_enabled",
        translation_key="charging_location_5_timer_3_enabled",
        data_key="charging_location_5_timer_3_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # 3 departure timers. The existing ``departure_timer_X_switch``
    # entities are write-able and conflate read+write, which makes them
    # awkward as conditions in template automations. These pure-read
    # binary_sensors expose the same field with PRESENCE semantics so
    # automations can ``binary_sensor.<vin>_departure_timer_1_enabled``
    # without accidentally toggling the timer in a template loop.
    VagBinarySensorDescription(
        key="departure_timer_1_enabled",
        translation_key="departure_timer_1_enabled",
        data_key="departure_timer_1_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="departure_timer_2_enabled",
        translation_key="departure_timer_2_enabled",
        data_key="departure_timer_2_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="departure_timer_3_enabled",
        translation_key="departure_timer_3_enabled",
        data_key="departure_timer_3_enabled",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Companion (ADB) only — the timer page's Repeat switch: off means the
    # timer runs once, on its one weekday.
    VagBinarySensorDescription(
        key="departure_timer_1_repeat",
        translation_key="departure_timer_1_repeat",
        data_key="departure_timer_1_repeat",
        condition="electric",
        icon="mdi:repeat",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="departure_timer_2_repeat",
        translation_key="departure_timer_2_repeat",
        data_key="departure_timer_2_repeat",
        condition="electric",
        icon="mdi:repeat",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagBinarySensorDescription(
        key="departure_timer_3_repeat",
        translation_key="departure_timer_3_repeat",
        data_key="departure_timer_3_repeat",
        condition="electric",
        icon="mdi:repeat",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)
BINARY_DESCRIPTIONS = BINARY_DESCRIPTIONS + _NEW_BINARY

# Keys the default-on hide-empty gate must NOT skip on an electric car, so the
# entity exists as "unknown" instead of vanishing after a restart. Since 5.3.0
# (#1739) the mapper no longer infers plug_connected from a scheduled charging
# plan, so a portal car that ships no plug field keeps None here, and the gate
# then dropped the entity (#2135). The value logic is unchanged: None stays None.
_SPAWN_WITHOUT_DATA: frozenset[str] = frozenset({"plug_connected"})

# v1.11.0 — same phantom-entity-prevention pattern as sensor.py.
_DATA_PRESENT_REQUIRED: frozenset[str] = frozenset({
    # Companion (ADB) only: the timer page's Repeat switch. No cloud parser fills it.
    "departure_timer_1_repeat",
    "departure_timer_2_repeat",
    "departure_timer_3_repeat",
    # Companion only: unread location slots must not create entities.
    "charging_location_1_active",
    "charging_location_1_reduced_ac_current",
    "charging_location_1_auto_release_connector",
    "charging_location_1_timer_1_enabled",
    "charging_location_1_timer_2_enabled",
    "charging_location_1_timer_3_enabled",
    "charging_location_2_active",
    "charging_location_2_reduced_ac_current",
    "charging_location_2_auto_release_connector",
    "charging_location_2_timer_1_enabled",
    "charging_location_2_timer_2_enabled",
    "charging_location_2_timer_3_enabled",
    "charging_location_3_active",
    "charging_location_3_reduced_ac_current",
    "charging_location_3_auto_release_connector",
    "charging_location_3_timer_1_enabled",
    "charging_location_3_timer_2_enabled",
    "charging_location_3_timer_3_enabled",
    "charging_location_4_active",
    "charging_location_4_reduced_ac_current",
    "charging_location_4_auto_release_connector",
    "charging_location_4_timer_1_enabled",
    "charging_location_4_timer_2_enabled",
    "charging_location_4_timer_3_enabled",
    "charging_location_5_active",
    "charging_location_5_reduced_ac_current",
    "charging_location_5_auto_release_connector",
    "charging_location_5_timer_1_enabled",
    "charging_location_5_timer_2_enabled",
    "charging_location_5_timer_3_enabled",

    "battery_care_enabled",
    # v1.26.0 Welle-6 Feature Backlog (#173) — phantom protection.
    # Brand-restricted at parser level (only populated when backend
    # ships the field). Other vehicles → field stays None → no phantom.
    "auto_unlock_when_charged",
    "climate_at_unlock",
    "window_heating_enabled",
    # v2.2.0 Phase 7 PR #1 — Skoda-only `readiness.ignitionOn`.
    # Other brands leave field None → no phantom entity.
    "ignition_on",
    # v2.15.4 (#523) — EU Data Act portal climatisation settings. EU-Data-Act
    # dialect only; vehicles/channels without the field stay None → no phantom.
    # v2.15.9 (#597 audi Scout) — selectivestatus rear-zone enable flags.
    # Rear-zone climate is option-dependent; cars without it leave the
    # field None → no phantom binary sensor surfaces.
    "climate_zone_rear_left",
    "climate_zone_rear_right",
})


# b13 — platinum parallel-updates rule: the coordinator's background poll
# loop owns every API request, so entity updates need no throttling. HA reads
# this MODULE-level constant (an entity attr is a no-op).
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors. v1.25.0 PR-C: dynamic listener spawn —
    all 4 sub-loops (descriptions / doors / windows / lights) run
    per-VIN once, idempotently re-run when new vehicles wake up."""
    coordinator: VagConnectCoordinator = entry.runtime_data
    # b3 — "hide entities without data" (default on): skip binary sensors whose
    # value hasn't arrived (None) so the device isn't flooded with "unknown".
    # Only None is treated as "no data" — False is a real "off" reading. The
    # per-id spawner re-spawns the sensor when its value first appears.
    from .const import CONF_HIDE_EMPTY_ENTITIES  # noqa: PLC0415
    from .companion.entity_twins import has_control_twin, remove_twin  # noqa: PLC0415
    hide_empty = bool(entry.options.get(
        CONF_HIDE_EMPTY_ENTITIES,
        entry.data.get(CONF_HIDE_EMPTY_ENTITIES, True),
    ))

    def _build_for_vin(vin: str, vehicle: dict) -> list:
        entities: list = []
        has_battery = vehicle.get("has_battery", False)
        for desc in BINARY_DESCRIPTIONS:
            if desc.condition == "electric" and not has_battery:
                continue
            if has_control_twin(coordinator, vin, vehicle, "binary_sensor", desc.key):
                remove_twin(hass, "binary_sensor", vin, desc.key)
                continue
            # v1.11.0 (#91) — phantom-entity prevention.
            if (
                desc.key in _DATA_PRESENT_REQUIRED
                and vehicle.get(desc.data_key) is None
            ):
                continue
            # b3 — broad hide-empty (None only, so a real False still shows).
            # Keys in _SPAWN_WITHOUT_DATA are exempt (#2135); they are all
            # condition="electric", so a combustion car never reaches this point.
            if (
                hide_empty
                and desc.data_key
                and vehicle.get(desc.data_key) is None
                and desc.key not in _SPAWN_WITHOUT_DATA
            ):
                continue
            entities.append(VagConnectBinarySensor(coordinator, vin, desc))

        # One connectivity sensor per armed read channel (#1286).
        for token in (vehicle.get("channel_status") or {}):
            entities.append(VagSourceConnectivitySensor(coordinator, vin, token))
        return entities

    register_dynamic_spawner(entry, coordinator, async_add_entities, _build_for_vin)


class VagConnectBinarySensor(VagConnectEntity, BinarySensorEntity):
    entity_description: VagBinarySensorDescription

    def __init__(self, coordinator: VagConnectCoordinator, vin: str, description: VagBinarySensorDescription) -> None:
        super().__init__(coordinator, vin, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        val = self._vehicle.get(self.entity_description.data_key)
        if val is None:
            return None
        # HA's LOCK class means on = unlocked, the field means True = locked. The
        # lock entity reads the same field without this inversion.
        if (
            self.entity_description.device_class
            == BinarySensorDeviceClass.LOCK
        ):
            return not bool(val)
        return bool(val)


class VagSourceConnectivitySensor(VagConnectEntity, BinarySensorEntity):
    """Connectivity indicator for ONE read channel (data source).

    ON = the car is connected to that source, whether it is actively feeding values
    or sitting on standby (e.g. the Škoda official API contributes as an active live
    source on healthy cycles and also serves as the hard-failure failover). Answers
    "which sources am I connected to",
    per source, across every brand (#1286). The live detail — active vs standby, how
    many of the car's readings this source provides, when it last contributed — is
    exposed as attributes.
    """

    # Stay visible when the car's poll fails — a connectivity indicator that
    # disappears exactly when connectivity drops is worse than useless.
    _stay_available_on_poll_failure = True

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:transit-connection-variant"
    _attr_translation_key = "data_source"

    def __init__(
        self, coordinator: VagConnectCoordinator, vin: str, token: str
    ) -> None:
        super().__init__(coordinator, vin, f"connectivity_{token}")
        self._token = token
        from ._channel_labels import channel_display_name  # noqa: PLC0415
        self._attr_translation_placeholders = {"source": channel_display_name(token)}

    def _status(self) -> dict[str, Any]:
        cs = self._vehicle.get("channel_status")
        if isinstance(cs, dict):
            s = cs.get(self._token)
            if isinstance(s, dict):
                return s
        return {}

    @property
    def is_on(self) -> bool | None:
        s = self._status()
        # No status entry (channel no longer armed) → None, which HA renders as
        # state "unknown" (not "unavailable", which would need `available=False`,
        # and not a misleading "off"/disconnected).
        return bool(s.get("armed")) if s else None

    def _platform_attributes(self) -> dict[str, Any] | None:
        s = self._status()
        if not s:
            return None
        if s.get("active"):
            status = "active"
        elif s.get("failover"):
            status = "standby (failover)"
        else:
            status = "standby"
        attrs: dict[str, Any] = {"status": status}
        if s.get("active_values") is not None:
            attrs["active_entities"] = s.get("active_values")
            attrs["total_entities"] = s.get("total_values")
        if s.get("last_active"):
            attrs["last_active"] = s.get("last_active")
        return attrs
