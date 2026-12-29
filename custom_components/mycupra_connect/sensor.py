# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sensor platform for MyCupra Connect.

The VagSensorDescription.condition field gates sensor creation:
  "electric"  — EV and PHEV only (has_battery=True)
  "combustion" — combustion and PHEV only (has_combustion=True)
  None        — all vehicles

charging_rate_kmh uses SensorDeviceClass.SPEED so HA auto-converts km/h ↔ mph
based on the user's unit system preference.
"""
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfLength,
    UnitOfPower,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import VagConnectCoordinator
from .entity_base import VagConnectEntity, register_dynamic_spawner

_LOGGER = logging.getLogger(__name__)

# Device classes whose state Home Assistant parses as a number. DATE and
# TIMESTAMP are deliberately absent: they are datetimes and have their own
# handling in native_value above. Used by the schema-drift guard there.
_NUMERIC_DEVICE_CLASSES = frozenset({
    SensorDeviceClass.BATTERY,
    SensorDeviceClass.CURRENT,
    SensorDeviceClass.DISTANCE,
    SensorDeviceClass.DURATION,
    SensorDeviceClass.ENERGY,
    SensorDeviceClass.ENERGY_STORAGE,
    SensorDeviceClass.POWER,
    SensorDeviceClass.PRESSURE,
    SensorDeviceClass.SPEED,
    SensorDeviceClass.TEMPERATURE,
    SensorDeviceClass.VOLTAGE,
    SensorDeviceClass.VOLUME,
    SensorDeviceClass.VOLUME_STORAGE,
})


@dataclass(frozen=True)
class VagSensorDescription(SensorEntityDescription):
    """Sensor description with coordinator data key, condition, and optional default-disabled flag."""

    data_key: str = ""
    condition: str | None = None  # "electric" | "combustion" | None
    suggested_display_precision: int | None = None


SENSOR_DESCRIPTIONS: tuple[VagSensorDescription, ...] = (

    VagSensorDescription(
        key="fuel_level",
        translation_key="fuel_level",
        data_key="fuel_level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gas-station",
        condition="combustion",
    ),
    VagSensorDescription(
        key="battery_soc",
        translation_key="battery_soc",
        data_key="battery_soc",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:battery-charging",
        condition="electric",
    ),
    VagSensorDescription(
        key="range_km",
        translation_key="range_km",
        data_key="range_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:map-marker-distance",
        suggested_display_precision=0,
    ),

    # v1.10.0 (#94, #91) — explicit per-energy-source range sensors.
    # Conditional creation in ``async_setup_entry`` is data-present-gated
    # in addition to the ``condition`` flag: even an EV that *has*
    # has_battery=True won't get a phantom ``electric_range_km`` entity
    # if the API didn't actually publish ``electric_range_km`` for it.
    # That solves the "unknown" clutter complaint in #94.
    VagSensorDescription(
        key="electric_range_km",
        translation_key="electric_range_km",
        data_key="electric_range_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:battery-charging-outline",
        condition="electric",
        suggested_display_precision=0,
    ),
    VagSensorDescription(
        key="combustion_range_km",
        translation_key="combustion_range_km",
        data_key="combustion_range_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gas-station",
        condition="combustion",
        suggested_display_precision=0,
    ),

    VagSensorDescription(
        key="odometer_km",
        translation_key="odometer_km",
        data_key="odometer_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        icon="mdi:counter",
        suggested_display_precision=0,
    ),

    VagSensorDescription(
        key="charging_state",
        translation_key="charging_state",
        data_key="charging_state",
        icon="mdi:ev-plug-type2",
        condition="electric",
    ),
    VagSensorDescription(
        key="plug_state",
        translation_key="plug_state",
        data_key="plug_state",
        icon="mdi:power-plug",
        condition="electric",
        # #1055 — enum sensor so HA localizes the state label. Values are
        # normalized to this set in coordinator._enrich (anything else → None).
        device_class=SensorDeviceClass.ENUM,
        options=["connected", "disconnected"],
    ),
    # v2.22.0 (evcc) — normalized IEC-61851 charge status (A=unplugged /
    # B=plugged-idle / C=charging) for the evcc connector's custom-vehicle
    # `status` field (our raw charging_state strings don't map to A/B/C).
    # Diagnostic + opt-in (enable it under the device if you use evcc);
    # electric-only. Always A/B/C — computed in coordinator._enrich. See
    # docs/EVCC.md.
    VagSensorDescription(
        key="evcc_charge_status",
        translation_key="evcc_charge_status",
        data_key="evcc_charge_status",
        icon="mdi:ev-station",
        condition="electric",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    VagSensorDescription(
        key="target_soc",
        translation_key="target_soc",
        data_key="target_soc",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:battery-charging-high",
        condition="electric",
    ),
    VagSensorDescription(
        key="charging_power_kw",
        translation_key="charging_power_kw",
        data_key="charging_power_kw",
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:flash",
        condition="electric",
    ),
    VagSensorDescription(
        key="charging_rate_kmh",
        translation_key="charging_rate_kmh",
        data_key="charging_rate_kmh",
        # km/h = km Reichweite pro Stunde → device_class=SPEED → HA rechnet km/h ↔ mph
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:battery-charging-outline",
        condition="electric",
        suggested_display_precision=0,
    ),
    # ETA in minutes until the climate target temperature is reached.
    VagSensorDescription(
        key="climate_remaining_time_min",
        translation_key="climate_remaining_time_min",
        data_key="climate_remaining_time_min",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:fan-clock",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    # Companion only — charging locations, in the app's list order.
    VagSensorDescription(
        key="charging_location_count",
        translation_key="charging_location_count",
        data_key="charging_location_count",
        condition="electric",
        icon="mdi:map-marker-multiple",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_current",
        translation_key="charging_location_current",
        data_key="charging_location_current",
        condition="electric",
        icon="mdi:map-marker-check",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_name",
        translation_key="charging_location_1_name",
        data_key="charging_location_1_name",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_active_timers",
        translation_key="charging_location_1_active_timers",
        data_key="charging_location_1_active_timers",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_timer_1_time",
        translation_key="charging_location_1_timer_1_time",
        data_key="charging_location_1_timer_1_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_timer_1_weekdays",
        translation_key="charging_location_1_timer_1_weekdays",
        data_key="charging_location_1_timer_1_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_timer_2_time",
        translation_key="charging_location_1_timer_2_time",
        data_key="charging_location_1_timer_2_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_timer_2_weekdays",
        translation_key="charging_location_1_timer_2_weekdays",
        data_key="charging_location_1_timer_2_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_timer_3_time",
        translation_key="charging_location_1_timer_3_time",
        data_key="charging_location_1_timer_3_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_1_timer_3_weekdays",
        translation_key="charging_location_1_timer_3_weekdays",
        data_key="charging_location_1_timer_3_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_name",
        translation_key="charging_location_2_name",
        data_key="charging_location_2_name",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_active_timers",
        translation_key="charging_location_2_active_timers",
        data_key="charging_location_2_active_timers",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_timer_1_time",
        translation_key="charging_location_2_timer_1_time",
        data_key="charging_location_2_timer_1_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_timer_1_weekdays",
        translation_key="charging_location_2_timer_1_weekdays",
        data_key="charging_location_2_timer_1_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_timer_2_time",
        translation_key="charging_location_2_timer_2_time",
        data_key="charging_location_2_timer_2_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_timer_2_weekdays",
        translation_key="charging_location_2_timer_2_weekdays",
        data_key="charging_location_2_timer_2_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_timer_3_time",
        translation_key="charging_location_2_timer_3_time",
        data_key="charging_location_2_timer_3_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_2_timer_3_weekdays",
        translation_key="charging_location_2_timer_3_weekdays",
        data_key="charging_location_2_timer_3_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_name",
        translation_key="charging_location_3_name",
        data_key="charging_location_3_name",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_active_timers",
        translation_key="charging_location_3_active_timers",
        data_key="charging_location_3_active_timers",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_timer_1_time",
        translation_key="charging_location_3_timer_1_time",
        data_key="charging_location_3_timer_1_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_timer_1_weekdays",
        translation_key="charging_location_3_timer_1_weekdays",
        data_key="charging_location_3_timer_1_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_timer_2_time",
        translation_key="charging_location_3_timer_2_time",
        data_key="charging_location_3_timer_2_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_timer_2_weekdays",
        translation_key="charging_location_3_timer_2_weekdays",
        data_key="charging_location_3_timer_2_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_timer_3_time",
        translation_key="charging_location_3_timer_3_time",
        data_key="charging_location_3_timer_3_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_3_timer_3_weekdays",
        translation_key="charging_location_3_timer_3_weekdays",
        data_key="charging_location_3_timer_3_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_name",
        translation_key="charging_location_4_name",
        data_key="charging_location_4_name",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_active_timers",
        translation_key="charging_location_4_active_timers",
        data_key="charging_location_4_active_timers",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_timer_1_time",
        translation_key="charging_location_4_timer_1_time",
        data_key="charging_location_4_timer_1_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_timer_1_weekdays",
        translation_key="charging_location_4_timer_1_weekdays",
        data_key="charging_location_4_timer_1_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_timer_2_time",
        translation_key="charging_location_4_timer_2_time",
        data_key="charging_location_4_timer_2_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_timer_2_weekdays",
        translation_key="charging_location_4_timer_2_weekdays",
        data_key="charging_location_4_timer_2_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_timer_3_time",
        translation_key="charging_location_4_timer_3_time",
        data_key="charging_location_4_timer_3_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_4_timer_3_weekdays",
        translation_key="charging_location_4_timer_3_weekdays",
        data_key="charging_location_4_timer_3_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_name",
        translation_key="charging_location_5_name",
        data_key="charging_location_5_name",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_active_timers",
        translation_key="charging_location_5_active_timers",
        data_key="charging_location_5_active_timers",
        condition="electric",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_timer_1_time",
        translation_key="charging_location_5_timer_1_time",
        data_key="charging_location_5_timer_1_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_timer_1_weekdays",
        translation_key="charging_location_5_timer_1_weekdays",
        data_key="charging_location_5_timer_1_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_timer_2_time",
        translation_key="charging_location_5_timer_2_time",
        data_key="charging_location_5_timer_2_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_timer_2_weekdays",
        translation_key="charging_location_5_timer_2_weekdays",
        data_key="charging_location_5_timer_2_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_timer_3_time",
        translation_key="charging_location_5_timer_3_time",
        data_key="charging_location_5_timer_3_time",
        condition="electric",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="charging_location_5_timer_3_weekdays",
        translation_key="charging_location_5_timer_3_weekdays",
        data_key="charging_location_5_timer_3_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # v2.31.0 (8.15.0 APK) — Škoda departure-timer times (read-only).
    VagSensorDescription(
        key="departure_timer_1_time",
        translation_key="departure_timer_1_time",
        data_key="departure_timer_1_time",
        condition="electric",
        icon="mdi:clock-time-four-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="departure_timer_2_time",
        translation_key="departure_timer_2_time",
        data_key="departure_timer_2_time",
        condition="electric",
        icon="mdi:clock-time-four-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="departure_timer_3_time",
        translation_key="departure_timer_3_time",
        data_key="departure_timer_3_time",
        condition="electric",
        icon="mdi:clock-time-four-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Companion (ADB) only — each timer's days from the VW app's timer page,
    # as Home Assistant weekday codes ("mon,tue,wed,thu,fri").
    VagSensorDescription(
        key="departure_timer_1_weekdays",
        translation_key="departure_timer_1_weekdays",
        data_key="departure_timer_1_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="departure_timer_2_weekdays",
        translation_key="departure_timer_2_weekdays",
        data_key="departure_timer_2_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    VagSensorDescription(
        key="departure_timer_3_weekdays",
        translation_key="departure_timer_3_weekdays",
        data_key="departure_timer_3_weekdays",
        condition="electric",
        icon="mdi:calendar-week",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),

    VagSensorDescription(
        key="climatisation_state",
        translation_key="climatisation_state",
        data_key="climatisation_state",
        icon="mdi:thermometer",
    ),
    VagSensorDescription(
        key="target_temperature",
        translation_key="target_temperature",
        data_key="target_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:thermometer-auto",
    ),

    VagSensorDescription(
        key="outside_temp",
        translation_key="outside_temp",
        data_key="outside_temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:thermometer",
    ),

    VagSensorDescription(
        key="service_km",
        translation_key="service_km",
        data_key="service_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:wrench-clock",
        suggested_display_precision=0,
    ),
    # v1.11.0 (#91 closure) — explicit "days remaining" int sensor
    # alongside the DATE sensor above. The DATE conversion loses the
    # exact day count; this one keeps it for users who want "5 Tage"
    # rather than "May 5". Unit "d" makes HA render "5 d" automatically.
    VagSensorDescription(
        key="service_due_in_days",
        translation_key="service_due_in_days",
        data_key="service_due_in_days",
        native_unit_of_measurement="d",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:calendar-clock",
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
    VagSensorDescription(
        key="oil_service_km",
        translation_key="oil_service_km",
        data_key="oil_service_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:oil",
        condition="combustion",
        suggested_display_precision=0,
    ),
    # v1.11.0 (#91 closure) — explicit oil-service days int sensor.
    VagSensorDescription(
        key="oil_service_due_in_days",
        translation_key="oil_service_due_in_days",
        data_key="oil_service_due_in_days",
        native_unit_of_measurement="d",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:oil",
        entity_category=EntityCategory.DIAGNOSTIC,
        condition="combustion",
        suggested_display_precision=0,
    ),




    VagSensorDescription(
        key="last_updated_at",
        translation_key="last_updated_at",
        data_key="last_updated_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-check-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),


    # ── AdBlue (Diesel) ──────────────────────────────────────────────────────
    VagSensorDescription(
        key="adblue_range_km",
        translation_key="adblue_range_km",
        data_key="adblue_range_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:water-check",
        condition="combustion",
        suggested_display_precision=0,
    ),






    # ── v1.9.0 Vehicle Data Scout + Error Reporter ────────────────────────────
    # Two diagnostic sensors that surface drift / runtime errors detected
    # by the integration so users can 1-click report them via the HA Repair
    # dashboard. data_key="" — value comes from coordinator helpers, not
    # the vehicle dict — see ``ReporterSensor.native_value``.
    # ── v1.14.0 (#24) — Trip Statistics (Audi + VW EU) ────────────────
    # Subscription-required (Audi connect Plus / WeConnect Plus).
    # Phase 3 capability gate (#56) hides these entities for accounts
    # without the subscription. Data populated by 1h cache cycle in
    # ``coordinator.refresh_trip_statistics`` from the CARIAD-BFF
    # ``GET /vehicle/v1/vehicles/{vin}/tripstatistics`` endpoint.
    # ``recent_trips`` (list of last 5) lives in
    # ``last_trip_distance_km.extra_state_attributes`` to avoid the
    # 255-char state limit for list-shaped data.
    VagSensorDescription(
        key="last_trip_distance_km",
        translation_key="last_trip_distance_km",
        data_key="last_trip_distance_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:road-variant",
        suggested_display_precision=1,
    ),
    VagSensorDescription(
        key="last_trip_avg_speed_kmh",
        translation_key="last_trip_avg_speed_kmh",
        data_key="last_trip_avg_speed_kmh",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:speedometer",
        suggested_display_precision=0,
    ),
    # b8 (#1310, indigomejor) — last-trip travel time. Already parsed into
    # last_trip_duration_min (minutes) by every trip-capable brand but had no entity.
    # Per-trip → MEASUREMENT (resets each ignition cycle; NOT the cumulative
    # TOTAL_INCREASING the lifetime_travel_time_min sibling uses). myskoda +
    # volkswagencarnet both expose it as DURATION / minutes / MEASUREMENT.
    VagSensorDescription(
        key="last_trip_duration_min",
        translation_key="last_trip_duration_min",
        data_key="last_trip_duration_min",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:map-clock-outline",
        suggested_display_precision=0,
    ),
    VagSensorDescription(
        key="remaining_charge_time_min",
        translation_key="remaining_charge_time_min",
        data_key="remaining_charge_time_min",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:battery-clock",
    ),
    VagSensorDescription(
        key="last_trip_avg_fuel_consumption_l_100km",
        translation_key="last_trip_avg_fuel_consumption_l_100km",
        data_key="last_trip_avg_fuel_consumption_l_100km",
        native_unit_of_measurement="L/100 km",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gas-station",
        suggested_display_precision=1,
        condition="combustion",
    ),
    VagSensorDescription(
        key="last_trip_avg_electric_consumption_kwh_100km",
        translation_key="last_trip_avg_electric_consumption_kwh_100km",
        data_key="last_trip_avg_electric_consumption_kwh_100km",
        native_unit_of_measurement="kWh/100 km",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:lightning-bolt",
        suggested_display_precision=1,
        condition="electric",
    ),
    # Companion only — the VW app's "Last long-haul trip" card (driving data
    # read), its own family next to the single and since-refuelling trips.
    VagSensorDescription(
        key="companion_long_trip_distance_km",
        translation_key="companion_long_trip_distance_km",
        data_key="companion_long_trip_distance_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:road-variant",
        suggested_display_precision=1,
    ),
    VagSensorDescription(
        key="companion_long_trip_duration_min",
        translation_key="companion_long_trip_duration_min",
        data_key="companion_long_trip_duration_min",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:map-clock-outline",
        suggested_display_precision=0,
    ),
    VagSensorDescription(
        key="companion_long_trip_avg_speed_kmh",
        translation_key="companion_long_trip_avg_speed_kmh",
        data_key="companion_long_trip_avg_speed_kmh",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:speedometer",
        suggested_display_precision=0,
    ),
    VagSensorDescription(
        key="companion_long_trip_avg_fuel_consumption_l_100km",
        translation_key="companion_long_trip_avg_fuel_consumption_l_100km",
        data_key="companion_long_trip_avg_fuel_consumption_l_100km",
        native_unit_of_measurement="L/100 km",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gas-station",
        suggested_display_precision=1,
        condition="combustion",
    ),
    VagSensorDescription(
        key="companion_long_trip_avg_electric_consumption_kwh_100km",
        translation_key="companion_long_trip_avg_electric_consumption_kwh_100km",
        data_key="companion_long_trip_avg_electric_consumption_kwh_100km",
        native_unit_of_measurement="kWh/100 km",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:lightning-bolt",
        suggested_display_precision=1,
        condition="electric",
    ),



    # b1/C1 — data provenance. Shows which channel(s) produced the snapshot,
    # e.g. "eu_data_act+mbb" when several contributed, or the single channel's
    # name when one did.
    # v2.18.0 (B2) — this used to appear only on multi-channel entries, because
    # a car with no supplementary channel skipped the merge and so had no
    # provenance at all. Every snapshot is attributed now, so the sensor answers
    # "where is this car's data from" for everyone. Still gated on data-present,
    # so a car that produced nothing yet doesn't get a phantom.
    VagSensorDescription(
        key="data_source_channel",
        translation_key="data_source_channel",
        data_key="source_channel",
        icon="mdi:transit-connection-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    VagSensorDescription(
        key="error_reporter_count",
        translation_key="error_reporter_count",
        data_key="",
        icon="mdi:alert-circle-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # v2.7.0b11 — comma-joined string of every backend warning.
    # Surfaces brand-specific warning types (Audi STO/towing-bracket,
    # etc) that the warning_oil/engine/brake/tyre family of binary
    # sensors misses. Text-only diagnostic sensor.
    VagSensorDescription(
        key="warning_messages",
        translation_key="warning_messages",
        data_key="warning_messages",
        icon="mdi:alert-decagram-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # v2.2.0 Phase 7 PR #2 — VW EU + Audi aggregate count of enabled
    # departure timers (0-3). Saves users the templating effort of
    # summing 3 separate binary states. Diagnostic category.
    VagSensorDescription(
        key="departure_timer_enabled_count",
        translation_key="departure_timer_enabled_count",
        data_key="departure_timer_enabled_count",
        icon="mdi:counter",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # v2.10.0 - refuel-trip aggregator (since last tank fill / charge).
    # CARIAD BFF tripstatistics?type=cyclic. Energy-Dashboard friendly.
    VagSensorDescription(
        key="refuel_trip_distance_km",
        translation_key="refuel_trip_distance_km",
        data_key="refuel_trip_distance_km",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:map-marker-path",
        suggested_display_precision=1,
    ),
    VagSensorDescription(
        key="refuel_trip_duration_min",
        translation_key="refuel_trip_duration_min",
        data_key="refuel_trip_duration_min",
        native_unit_of_measurement="min",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:timer-outline",
    ),
    VagSensorDescription(
        key="refuel_trip_avg_speed_kmh",
        translation_key="refuel_trip_avg_speed_kmh",
        data_key="refuel_trip_avg_speed_kmh",
        native_unit_of_measurement="km/h",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:speedometer-medium",
        suggested_display_precision=1,
    ),
    VagSensorDescription(
        key="refuel_trip_avg_fuel_consumption_l_100km",
        translation_key="refuel_trip_avg_fuel_consumption_l_100km",
        data_key="refuel_trip_avg_fuel_consumption_l_100km",
        native_unit_of_measurement="L/100km",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:fuel",
        suggested_display_precision=1,
    ),
    VagSensorDescription(
        key="refuel_trip_avg_electric_consumption_kwh_100km",
        translation_key="refuel_trip_avg_electric_consumption_kwh_100km",
        data_key="refuel_trip_avg_electric_consumption_kwh_100km",
        native_unit_of_measurement="kWh/100km",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:lightning-bolt",
        suggested_display_precision=1,
    ),


    VagSensorDescription(
        key="max_charge_current_ac",
        translation_key="max_charge_current_ac",
        data_key="max_charge_current_ac",
        icon="mdi:current-ac",
        condition="electric",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),

    # Companion (VW app): the Air Conditioning sheet's mode, i.e. what Start
    # starts. In the window heating mode the app disables the temperature dial.
    VagSensorDescription(
        key="climate_start_mode",
        translation_key="climate_start_mode",
        data_key="climate_start_mode",
        icon="mdi:air-conditioner",
        device_class=SensorDeviceClass.ENUM,
        options=["air_conditioning", "window_heating"],
    ),
)

# Sensor keys that read from coordinator helpers instead of the per-vehicle
# data dict. Kept in a frozenset so ``async_setup_entry`` can dispatch to
# the right entity class without scattering branch logic.
_REPORTER_KEYS: frozenset[str] = frozenset({
    "error_reporter_count",
})

# Keys the default-on hide-empty gate must NOT skip on an electric car, so the
# entity exists as "unknown" instead of vanishing after a restart. Since 5.3.0
# (#1739) the mapper no longer infers the plug state from a scheduled charging
# plan, so a portal car that ships no plug field keeps None here, and the gate
# then dropped the entity (#2135). The value logic is unchanged: None stays None.
_SPAWN_WITHOUT_DATA: frozenset[str] = frozenset({"plug_state"})

# v1.10.0 (#94) — keys that require the field to be non-None at setup
# time before the entity is created. Prevents phantom "unknown" entities
# on vehicles whose API simply doesn't publish a particular range source.
# Adding to this set is a deliberate per-key opt-in: most existing sensors
# legitimately start as None and populate later, so they should NOT be
# gated this way.
_DATA_PRESENT_REQUIRED: frozenset[str] = frozenset({
    # Companion only: no entities before the app's long-haul card was read.
    "companion_long_trip_distance_km",
    "companion_long_trip_duration_min",
    "companion_long_trip_avg_speed_kmh",
    "companion_long_trip_avg_fuel_consumption_l_100km",
    "companion_long_trip_avg_electric_consumption_kwh_100km",
    # Companion only: unread location slots must not create entities.
    "charging_location_count",
    "charging_location_current",
    "charging_location_1_name",
    "charging_location_1_active_timers",
    "charging_location_1_timer_1_time",
    "charging_location_1_timer_1_weekdays",
    "charging_location_1_timer_2_time",
    "charging_location_1_timer_2_weekdays",
    "charging_location_1_timer_3_time",
    "charging_location_1_timer_3_weekdays",
    "charging_location_2_name",
    "charging_location_2_active_timers",
    "charging_location_2_timer_1_time",
    "charging_location_2_timer_1_weekdays",
    "charging_location_2_timer_2_time",
    "charging_location_2_timer_2_weekdays",
    "charging_location_2_timer_3_time",
    "charging_location_2_timer_3_weekdays",
    "charging_location_3_name",
    "charging_location_3_active_timers",
    "charging_location_3_timer_1_time",
    "charging_location_3_timer_1_weekdays",
    "charging_location_3_timer_2_time",
    "charging_location_3_timer_2_weekdays",
    "charging_location_3_timer_3_time",
    "charging_location_3_timer_3_weekdays",
    "charging_location_4_name",
    "charging_location_4_active_timers",
    "charging_location_4_timer_1_time",
    "charging_location_4_timer_1_weekdays",
    "charging_location_4_timer_2_time",
    "charging_location_4_timer_2_weekdays",
    "charging_location_4_timer_3_time",
    "charging_location_4_timer_3_weekdays",
    "charging_location_5_name",
    "charging_location_5_active_timers",
    "charging_location_5_timer_1_time",
    "charging_location_5_timer_1_weekdays",
    "charging_location_5_timer_2_time",
    "charging_location_5_timer_2_weekdays",
    "charging_location_5_timer_3_time",
    "charging_location_5_timer_3_weekdays",

    # b1/C1 — provenance sensor only spawns when a multi-channel merge set
    # source_channel (None on single-channel entries).
    "data_source_channel",
    "electric_range_km",
    "combustion_range_km",
    # #1902 (@keylogicjohan's ID.7) — the Battery level sensor was the odd one
    # out of its own family. ``electric_range_km``,
    # ``battery_available_kwh`` and ``battery_cap_kwh`` were all here already,
    # so a car that does not publish them gets no phantom entity — but
    # ``battery_soc`` was not, and his car publishes an energy content and no
    # state of charge. Once #1905 taught the drivetrain derivation to read that
    # energy content as a drive battery, his electric entities appeared, and
    # Battery level appeared with them: permanently empty, because the field it
    # reads is one his feed never sends.
    #
    # Safe for every other EV, and the spawner is why. register_dynamic_spawner
    # re-evaluates the build on every coordinator update and tracks what it has
    # already added, so a sensor gated here "still spawns the moment its value
    # arrives" — its own words. A normal EV therefore gets Battery level on the
    # first poll that carries a state of charge, and keeps it; only a car that
    # never sends one is spared the empty row. A restored snapshot also carries
    # battery_soc forward, so an existing entry has it at setup.
    "battery_soc",
    "departure_timer_1_time",
    "departure_timer_2_time",
    "departure_timer_3_time",
    # Companion (ADB) only: the departure-times read fills them.
    "departure_timer_1_weekdays",
    "departure_timer_2_weekdays",
    "departure_timer_3_weekdays",
    # v2.2.0 Phase 7 PR #2 — VW EU + Audi only (CARIAD-BFF
    # departureTimers block). Other brands' parsers don't populate
    # this aggregate → field stays None → no phantom entity.
    "departure_timer_enabled_count",
    # v2.10.0 — refuel-trip aggregator. Cars without ?type=cyclic
    # capability or that have never had a refuel/charge tracked yet
    # leave the fields None.
    "refuel_trip_distance_km",
    "refuel_trip_duration_min",
    "refuel_trip_avg_speed_kmh",
    "refuel_trip_avg_fuel_consumption_l_100km",
    "refuel_trip_avg_electric_consumption_kwh_100km",
    # v2.10.0 - structured warning lights from /v3/warninglights. Phantom-
    # protected because non-CUPRA brands won't poll the v3 endpoint and
    # leave warning_count/warning_messages at None.
    "warning_count",
    "warning_messages",
    "climate_start_mode",
    "evcc_charge_status",  # v2.22.0 — only set for EVs with charging data
    "max_charge_current_ac",
})


class VagLastVehicleSyncSensor(VagConnectEntity, SensorEntity):
    """#968 — when the car last sent the Volkswagen app data, for any reason.

    From the companion overview's "Synchronised … ago" line, read on every
    screen poll (the earliest time it can mean). Companion stream only: the
    cloud streams keep their own ``last_seen_at`` (Vehicle last reported).
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_vehicle_sync"
    _attr_icon = "mdi:car-clock"
    _stay_available_on_poll_failure = True

    def __init__(self, coordinator: VagConnectCoordinator, vin: str) -> None:
        super().__init__(coordinator, vin, "last_vehicle_sync")

    @property
    def native_value(self) -> datetime | None:
        raw = self._vehicle.get("companion_app_synced_at")
        if isinstance(raw, str):  # a restored snapshot carries ISO text
            try:
                raw = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                return None
        if not isinstance(raw, datetime):
            return None
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)


class VagAppRequestStatusSensor(VagConnectEntity, SensorEntity):
    """#968 — whether the app can send requests to the car, as the sync found.

    "available" when the app accepted Synchronise now, "restricted" when it
    answered with the car's power-budget alert (start the car to reset it).
    A pause still running from the last run shows as restricted until the
    first sync; unknown before any sync of this entry.
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["available", "restricted"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "app_request_status"
    _attr_icon = "mdi:car-connected"
    _stay_available_on_poll_failure = True

    def __init__(self, coordinator: VagConnectCoordinator, vin: str) -> None:
        super().__init__(coordinator, vin, "app_request_status")

    @property
    def native_value(self) -> str | None:
        state = self._vehicle.get("companion_request_state")
        return state if state in self._attr_options else None

    def _platform_attributes(self) -> dict[str, Any] | None:
        # Rule 9: commands run only on an app build verified for them.
        return {
            "app_version": self._vehicle.get("companion_app_version"),
            "commands_enabled": self._vehicle.get("companion_writes_enabled"),
        }


_ADDON_STATUS_OPTIONS = [
    "connected",
    "pairing",
    "needs_address",
    "pairing_failed",
    "starting",
    "adb_error",
    "waiting_for_phone",
    "unreachable",
]


def _companion_addon_status_value(health: dict[str, Any] | None) -> str | None:
    """#968 — derive the one-line add-on status from its /health phases.

    ``None`` before the first probe; ``"unreachable"`` when the probe failed
    (``{"unreachable": True}``). Otherwise a precedence over the sanitised
    phases: connected wins, then the pairing lifecycle, then the adb-server
    bring-up, falling back to "waiting for a phone". Returns ``None`` for an
    unrecognised shape so the enum sensor shows unknown rather than a bad state.
    """
    if not isinstance(health, dict):
        return None
    if health.get("unreachable"):
        return "unreachable"
    if health.get("connected"):
        return "connected"
    pairing = health.get("pairing_phase")
    if pairing in ("waiting", "pairing"):
        return "pairing"
    if pairing in ("ambiguous", "paired_needs_manual_address"):
        return "needs_address"
    if pairing in ("failed", "timeout", "expired", "needs_fresh_request"):
        return "pairing_failed"
    adb = health.get("adb_server_phase")
    if adb == "starting" or health.get("connection_phase") in (
        "waiting_for_adb_server",
        "awaiting_device",
    ):
        return "starting"
    if adb in ("failed", "timeout"):
        return "adb_error"
    # The add-on is up and answered, but no phone is connected and nothing is
    # mid-pairing — the resting state between pairing and a connected phone.
    return "waiting_for_phone"


class VagCompanionAddonStatusSensor(VagConnectEntity, SensorEntity):
    """#968 — the ADB Bridge add-on's status, from its /health phases.

    One line to watch while pairing a phone from Home Assistant. It stays
    available even while the car read fails — an unpaired add-on answers
    /health but has no phone, which is exactly when the user needs to see the
    pairing phase. Only the add-on's own phase names are shown; never an IP,
    serial, token or pairing code (``health`` already keeps those out).
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = _ADDON_STATUS_OPTIONS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "companion_addon_status"
    _attr_icon = "mdi:cellphone-link"
    _stay_available_on_poll_failure = True

    def __init__(self, coordinator: VagConnectCoordinator, vin: str) -> None:
        super().__init__(coordinator, vin, "companion_addon_status")

    @property
    def native_value(self) -> str | None:
        value = _companion_addon_status_value(self.coordinator.companion_addon_status)
        return value if value in self._attr_options else None

    def _platform_attributes(self) -> dict[str, Any] | None:
        health = self.coordinator.companion_addon_status
        if not isinstance(health, dict) or health.get("unreachable"):
            return None
        return {
            "connected": health.get("connected"),
            "pairing_phase": health.get("pairing_phase"),
            "connection_phase": health.get("connection_phase"),
            "adb_server_phase": health.get("adb_server_phase"),
            "selection_phase": health.get("selection_phase"),
            "token_required": health.get("token_required"),
        }


class VagCompanionChargeModeSensor(VagConnectEntity, SensorEntity):
    """The charge mode the Volkswagen app shows, read-only (companion).

    The range sheet's "Charging method" row, see ``CHARGE_MODES``.
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [
        "manual",
        "timer",
        "preferred_charging_times",
        "only_own_current",
        "immediate_discharging",
        "timer_charging_climatization",
    ]
    _attr_translation_key = "companion_charge_mode"
    _attr_icon = "mdi:ev-plug-type2"

    def __init__(self, coordinator: VagConnectCoordinator, vin: str) -> None:
        super().__init__(coordinator, vin, "charge_mode")

    @property
    def native_value(self) -> str | None:
        mode = self._vehicle.get("charge_mode")
        return mode if mode in self._attr_options else None


# b13 — platinum parallel-updates rule: the coordinator's background poll
# loop owns every API request, so entity updates need no throttling. HA reads
# this MODULE-level constant (an entity attr is a no-op).
PARALLEL_UPDATES = 0

# Companion: the app dial's reading next to the temperature the climate entity
# holds for the next Start.
_COMPANION_READ_OF_HELD = frozenset({"target_temperature"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensor-Entities einrichten.

    v1.25.0 PR-C: dynamic listener spawn — vehicles asleep at HA startup
    get their sensors spawned the moment data arrives in a subsequent
    poll, instead of users having to restart HA.
    """
    coordinator: VagConnectCoordinator = entry.runtime_data
    # v1.14.0 (#24) — read brand once for trip-stats brand-restriction.
    brand = str(entry.data.get("brand", "")).lower()
    # b3 — "hide entities without data" (default on): don't flood the device
    # with "unknown" sensors; only spawn data sensors once their value arrives
    # (the per-id spawner re-evaluates each poll, so late data still appears).
    from .const import CONF_HIDE_EMPTY_ENTITIES  # noqa: PLC0415
    hide_empty = bool(entry.options.get(
        CONF_HIDE_EMPTY_ENTITIES,
        entry.data.get(CONF_HIDE_EMPTY_ENTITIES, True),
    ))
    # #968 — the companion's own sync sensors. Last vehicle sync is a plain read
    # (any Volkswagen companion entry); App request status goes with the sync
    # slider (the preset maps "Synchronise now", outside Read-only Mode).
    from .companion.app_sync import preset_can_sync  # noqa: PLC0415
    from .companion.entity_twins import (  # noqa: PLC0415
        has_control_twin,
        remove_twin,
    )
    reads_sync_line = brand == "volkswagen"
    syncs_vehicle = (
        not coordinator.is_read_only()
        and preset_can_sync(brand)
    )
    # #968 — only an entry that reaches the phone through the ADB Bridge add-on
    # has an add-on to report on. Read the entry data directly (a real-valued
    # term, like the other companion gates use) so this never fires on a bare
    # MagicMock coordinator in the setup tests.
    from .const import (  # noqa: PLC0415
        CONF_COMPANION_USE_ADDON,
    )

    _entry_data = getattr(coordinator.entry, "data", None)
    uses_addon = bool(
        isinstance(_entry_data, dict) and _entry_data.get(CONF_COMPANION_USE_ADDON)
    )

    def _registered_here(vin: str, key: str) -> bool:
        """True if this config entry already has a sensor entity for *key*.

        #2072 — the range de-duplication below decides at build time and never
        removes anything, so leaving out a sensor that already exists turns it
        into an unavailable leftover. Only a real registry hit for THIS entry
        counts: a mocked or foreign answer must not switch the rule off.
        """
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

        from .const import (  # noqa: PLC0415
            DOMAIN,
            vehicle_unique_id,
        )

        registry = er.async_get(hass)
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN,
            vehicle_unique_id(vin, key),
        )
        if not isinstance(entity_id, str):
            return False
        reg_entry = registry.async_get(entity_id)
        owner = getattr(reg_entry, "config_entry_id", None)
        return isinstance(owner, str) and owner == entry.entry_id

    def _build_for_vin(vin: str, vehicle: dict) -> list:
        entities: list = []
        has_battery    = vehicle.get("has_battery", False)
        has_combustion = vehicle.get("has_combustion", False)

        for desc in SENSOR_DESCRIPTIONS:
            if desc.condition == "electric" and not has_battery:
                continue
            if desc.condition == "combustion" and not has_combustion:
                continue
            if has_control_twin(coordinator, vin, vehicle, "sensor", desc.key):
                remove_twin(hass, "sensor", vin, desc.key)
                continue
            if desc.key in _COMPANION_READ_OF_HELD:
                # What the app shows next to the value HA holds for the next
                # Start (the number / select): a diagnostic, not a second control.
                desc = replace(desc, entity_category=EntityCategory.DIAGNOSTIC)
            # v2.23.1 — de-duplicate the range family on single-energy cars. The
            # parser collapses range_km to the total on any non-hybrid, so on a
            # pure-combustion car range_km == combustion_range_km == total_range_km
            # (three identical "Reichweite" sensors). Keep the single range_km
            # headline and hide the redundant two. A real hybrid (battery AND
            # combustion) keeps all three because they genuinely differ, and
            # combustion_range_km is hidden ONLY when it actually equals range_km,
            # so a bi-fuel car reporting a distinct combustion range still keeps it.
            # #2072 — but not for a fuel range sensor that already exists: since
            # the carried main range follows this poll's fuel range, the two are
            # equal far more often, and a skipped existing sensor shows as
            # unavailable while automations still read it.
            if (
                desc.key == "combustion_range_km"
                and not has_battery
                and vehicle.get("combustion_range_km") == vehicle.get("range_km")
                and not _registered_here(vin, desc.key)
            ):
                continue
            if desc.key in _DATA_PRESENT_REQUIRED:
                _present = vehicle.get(desc.data_key)
                # v2.10.0 (charging_statistics) - some gated fields are list-
                # shaped with a ``default_factory=list`` default that yields
                # ``[]`` on absent data rather than ``None``. Treat both as
                # "not present" so the entity is skipped at spawn time.
                if (
                    _present is None
                    or (isinstance(_present, list) and not _present)
                    or (isinstance(_present, dict) and not _present)
                ):
                    continue
            # b3 — hide empty: skip data sensors with no value yet (reporters,
            # which read coordinator state with data_key="", are exempt). The
            # per-id spawner re-spawns the sensor when its value first arrives.
            # Keys in _SPAWN_WITHOUT_DATA stay (#2135); they are all
            # condition="electric", so a combustion car never reaches this point.
            if (
                hide_empty
                and desc.key not in _REPORTER_KEYS
                and desc.data_key
                and desc.key not in _SPAWN_WITHOUT_DATA
            ):
                _v = vehicle.get(desc.data_key)
                if _v is None or (isinstance(_v, (list, dict)) and not _v):
                    continue
            if desc.key in _REPORTER_KEYS:
                entities.append(ReporterSensor(coordinator, vin, desc))
            else:
                entities.append(VagConnectSensor(coordinator, vin, desc))

        if reads_sync_line:
            entities.append(VagLastVehicleSyncSensor(coordinator, vin))
        if syncs_vehicle:
            entities.append(VagAppRequestStatusSensor(coordinator, vin))
        if uses_addon:
            entities.append(VagCompanionAddonStatusSensor(coordinator, vin))
        if reads_sync_line and vehicle.get("has_battery"):
            entities.append(VagCompanionChargeModeSensor(coordinator, vin))
        return entities

    register_dynamic_spawner(entry, coordinator, async_add_entities, _build_for_vin)


# Keys that return 0 instead of None when not charging/driving
# This prevents the sensor showing "unavailable" while connected but idle
_ZERO_WHEN_IDLE: frozenset[str] = frozenset({
    "charging_power_kw",
    "charging_rate_kmh",
})


# Charge-session "minutes remaining" ETAs that must not keep a stale reading once
# the charge is over. Same freeze as _ZERO_WHEN_IDLE (backend keeps sending the
# last value, or the field stops arriving and last-known-value persistence holds
# it), but observed on EU-Data-Act portal cars too — a real capture on gr6803's
# VW ID.7 (#632) showed remaining_charge_time_min = 70 while the car sat at
# NOT_READY_FOR_CHARGING (also seen at 5 and 115 min on other portal VWs). Those
# cars never report plug_connected, so unlike _ZERO_WHEN_IDLE this rule can't gate
# on the plug; it keys on is_charging being *explicitly* False (never None /
# unknown, where the car might actually be charging). A charge ETA with no charge
# in progress is 0 by definition.
_ZERO_REMAINING_WHEN_NOT_CHARGING: frozenset[str] = frozenset({
    "remaining_charge_time_min",
})


class VagConnectSensor(VagConnectEntity, SensorEntity):
    entity_description: VagSensorDescription

    def __init__(
        self,
        coordinator: VagConnectCoordinator,
        vin: str,
        description: VagSensorDescription,
    ) -> None:
        super().__init__(coordinator, vin, description.key)
        self.entity_description = description
        if description.suggested_display_precision is not None:
            self._attr_suggested_display_precision = description.suggested_display_precision

    def _platform_attributes(self) -> dict[str, Any] | None:
        """The channel list on the data-source sensor; nothing on the others."""
        if self.entity_description.key != "data_source_channel":
            return None
        from ._channel_labels import channels_overview  # noqa: PLC0415
        from .cariad._util import json_safe_dict  # noqa: PLC0415

        raw = self._vehicle.get("source_channel")
        _display, labels = channels_overview(raw if isinstance(raw, str) else None)
        if not labels:
            return None
        # friendly per-channel list + the raw token join for support
        return json_safe_dict({"channels": labels, "raw": raw})

    @property
    def native_value(self) -> Any:
        val = self._vehicle.get(self.entity_description.data_key)
        # data_source_channel — show the friendly, de-duplicated channel list
        # ("Car-Net + EU Data Act portal") instead of the raw token join
        # ("eu_data_act+mbb"). The raw value stays in the ``raw`` attribute and
        # in ``source_channel`` itself, so nothing that keys on tokens changes.
        if self.entity_description.key == "data_source_channel":
            from ._channel_labels import channels_overview  # noqa: PLC0415
            display, _labels = channels_overview(
                val if isinstance(val, str) else None)
            return display
        # charging power / rate: the API either omits these when idle (None) OR,
        # on some backends, keeps reporting the last non-zero value for minutes
        # after a charge stops (#1090 — Audi e-tron GT). Force 0 in both cases,
        # but only while the plug is connected (so a detached car reads
        # "unavailable", not a fake 0) and only once charging is DEFINITIVELY
        # over — is_charging explicitly False and not conservation charging,
        # which legitimately draws a small amount of power to hold the SoC.
        if self.entity_description.key in _ZERO_WHEN_IDLE and self._vehicle.get(
            "plug_connected"
        ):
            state = str(self._vehicle.get("charging_state") or "").lower()
            charging_stopped = (
                self._vehicle.get("is_charging") is False
                and "conservation" not in state
            )
            if val is None or charging_stopped:
                return 0

        # The same reading without a connected plug: the phone sends no value once
        # the charge is over, and the last one would be carried on. Never a made-up
        # 0 while there is no value or the charging state is unknown.
        if (
            self.entity_description.key in _ZERO_WHEN_IDLE
            and val is not None
            and self._vehicle.get("is_charging") is False
            and "conservation" not in str(
                self._vehicle.get("charging_state") or ""
            ).lower()
        ):
            return 0

        # Charge-session "minutes remaining" ETA that froze on its last value
        # after the charge ended (#632 gr6803: 70 min while NOT_READY_FOR_CHARGING).
        # Only override an actual stale reading (val present) once charging is
        # explicitly False — never when is_charging is None/unknown, where the car
        # may still be charging and the ETA is real.
        if (
            self.entity_description.key in _ZERO_REMAINING_WHEN_NOT_CHARGING
            and val is not None
            and self._vehicle.get("is_charging") is False
        ):
            return 0

        # v2.7.0b5 — TIMESTAMP sensors: API ships ISO-8601 strings (e.g.
        # subscription_expiry_at returns "2026-06-16T22:34:00Z"). HA's
        # SensorDeviceClass.TIMESTAMP requires a timezone-aware datetime
        # object — feeding a str raises 'str has no attribute tzinfo'
        # and rejects the entity at add-time. Convert here so brand
        # parsers can stay loose (just hand through whatever the backend
        # gives us). Trailing 'Z' is handled by replacing it with +00:00
        # since datetime.fromisoformat predates RFC 3339 'Z' support on
        # older Python (3.10 and below).
        if (
            self.entity_description.device_class == SensorDeviceClass.TIMESTAMP
            and val is not None
        ):
            if isinstance(val, str):
                from datetime import datetime, timezone  # noqa: PLC0415
                try:
                    parsed = datetime.fromisoformat(val.replace("Z", "+00:00"))
                except ValueError:
                    return None
                # Defensive: ensure tz-aware. ISO strings without
                # timezone are assumed UTC (the backend convention).
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed

        # Schema-drift safety net. A backend field that turns from a number
        # into an enum string raises inside Home Assistant's state write, which
        # is outside the coordinator's parse guard, so it cannot be caught
        # there. It has happened for real: CUPRA firmware turned the max charge
        # current into "maximum"/"reduced" and the amp sensor blew up with
        # "could not convert string to float" (#392). That was patched per
        # field, in whichever parser had already been burned; this catches the
        # whole class once, at the boundary. Reports unknown instead of raising.
        # No-op for every field that is already numeric today, and untouched
        # for text sensors (no state class, no numeric device class).
        if (
            val is not None
            and not isinstance(val, (int, float))
            and (
                self.entity_description.state_class is not None
                or self.entity_description.device_class in _NUMERIC_DEVICE_CLASSES
            )
        ):
            from .cariad._util import safe_float  # noqa: PLC0415

            coerced = safe_float(val)
            if coerced is None:
                _LOGGER.warning(
                    "MyCupra Connect: %s received the non-numeric value %r, so it "
                    "reports unknown. This usually means the backend changed "
                    "the field's type.",
                    self.entity_description.key, val,
                )
            return coerced

        return val


class ReporterSensor(VagConnectSensor):
    """v1.9.0 — Error Reporter sensor.

    Reads from coordinator-level state (``error_buffer``) rather than the
    per-vehicle data dict. Surfaces the count so users can see failures at a
    glance, and points at
    the HA Repair issue (raised by the reporter pipeline) for the 1-click
    GitHub-or-Copy workflow.

    Per-VIN even though Error Reporter is account-wide — keeps the entity
    layout consistent with every other diagnostic sensor and means the
    sensor still appears even when a single vehicle in a multi-VIN setup
    becomes unavailable.
    """

    # The error count is exactly what you need when a poll fails, so
    # keep it available regardless of the per-vehicle poll outcome.
    _stay_available_on_poll_failure = True

    @property
    def native_value(self) -> Any:
        key = self.entity_description.key
        coord = self.coordinator
        if key == "error_reporter_count":
            # Account-wide count — auth/rate-limit errors aren't per-VIN
            # and the buffer is shared across all vehicles in the account.
            return coord.reporter_error_count() if hasattr(
                coord, "reporter_error_count"
            ) else 0
        return None

    def _platform_attributes(self) -> dict[str, Any] | None:
        """Surface a tiny preview so the entity card is informative.

        Privacy: every value here has already passed through
        ``mask_value`` / ``_redact`` upstream. Don't add raw fields.
        """
        key = self.entity_description.key
        coord = self.coordinator
        if key == "error_reporter_count":
            buffer = getattr(coord, "error_buffer", None)
            records = (buffer.records if buffer is not None else [])[-3:]
            return {
                "recent_types": [r.exception_type for r in records],
                "report_url": "https://github.com/zomtec/ha-mycupra-connect/issues/new",
            }
        return None
