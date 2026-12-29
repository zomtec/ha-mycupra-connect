# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Data model of a vehicle."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class VehicleData:
    """What one read of the app returned.

    A value the app did not show stays ``None``, so the entity is unknown
    instead of wrong.
    """

    vin: str
    model: str | None = None
    manufacturer: str | None = None

    # Drivetrain
    has_battery: bool = False
    has_combustion: bool = False
    is_hybrid: bool = False

    # Range and energy
    battery_soc: int | None = None
    fuel_level: int | None = None
    range_km: int | None = None
    electric_range_km: int | None = None
    combustion_range_km: int | None = None
    adblue_range_km: int | None = None
    odometer_km: int | None = None

    # Charging
    charging_state: str | None = None
    is_charging: bool | None = None
    plug_state: str | None = None
    plug_connected: bool | None = None
    charging_power_kw: float | None = None
    charging_rate_kmh: float | None = None
    remaining_charge_time_min: int | None = None
    target_soc: int | None = None
    charge_mode: str | None = None
    max_charge_current_ac: str | None = None
    auto_unlock_when_charged: bool | None = None
    # Battery care mode: the app can switch it on and off. No brand preset
    # reads it yet.
    battery_care_enabled: bool | None = None

    # Climate
    climatisation_state: str | None = None
    climatisation_active: bool | None = None
    climate_remaining_time_min: int | None = None
    climate_start_mode: str | None = None
    target_temperature: float | None = None
    outside_temp: float | None = None
    window_heating_front: bool | None = None
    climate_without_external_power: bool | None = None
    climate_at_unlock: bool | None = None
    window_heating_enabled: bool | None = None
    climate_zone_front_left: bool | None = None
    climate_zone_front_right: bool | None = None
    climate_zone_rear_left: bool | None = None
    climate_zone_rear_right: bool | None = None

    # State of the car
    doors_locked: bool | None = None
    ignition_on: bool | None = None
    latitude: float | None = None
    longitude: float | None = None
    warning_active: bool | None = None
    warning_count: int | None = 0
    warning_messages: str | None = None

    # Service
    service_km: int | None = None
    service_due_in_days: int | None = None
    oil_service_km: int | None = None
    oil_service_due_in_days: int | None = None

    # Trips
    last_trip_distance_km: float | None = None
    last_trip_duration_min: int | None = None
    last_trip_avg_speed_kmh: float | None = None
    last_trip_avg_fuel_consumption_l_100km: float | None = None
    last_trip_avg_electric_consumption_kwh_100km: float | None = None
    companion_long_trip_distance_km: float | None = None
    companion_long_trip_duration_min: int | None = None
    companion_long_trip_avg_speed_kmh: float | None = None
    companion_long_trip_avg_fuel_consumption_l_100km: float | None = None
    companion_long_trip_avg_electric_consumption_kwh_100km: float | None = None
    refuel_trip_distance_km: float | None = None
    refuel_trip_duration_min: int | None = None
    refuel_trip_avg_speed_kmh: float | None = None
    refuel_trip_avg_fuel_consumption_l_100km: float | None = None
    refuel_trip_avg_electric_consumption_kwh_100km: float | None = None

    # Departure timers
    departure_timer_enabled_count: int | None = None
    departure_timer_1_enabled: bool = False
    departure_timer_1_time: str | None = None
    departure_timer_1_weekdays: str | None = None
    departure_timer_1_repeat: bool | None = None
    departure_timer_2_enabled: bool = False
    departure_timer_2_time: str | None = None
    departure_timer_2_weekdays: str | None = None
    departure_timer_2_repeat: bool | None = None
    departure_timer_3_enabled: bool = False
    departure_timer_3_time: str | None = None
    departure_timer_3_weekdays: str | None = None
    departure_timer_3_repeat: bool | None = None

    # Charging locations
    charging_location_count: int | None = None
    charging_location_current: str | None = None
    charging_location_1_name: str | None = None
    charging_location_1_active: bool | None = None
    charging_location_1_active_timers: int | None = None
    charging_location_1_reduced_ac_current: bool | None = None
    charging_location_1_auto_release_connector: bool | None = None
    charging_location_1_timer_1_enabled: bool | None = None
    charging_location_1_timer_1_time: str | None = None
    charging_location_1_timer_1_weekdays: str | None = None
    charging_location_1_timer_2_enabled: bool | None = None
    charging_location_1_timer_2_time: str | None = None
    charging_location_1_timer_2_weekdays: str | None = None
    charging_location_1_timer_3_enabled: bool | None = None
    charging_location_1_timer_3_time: str | None = None
    charging_location_1_timer_3_weekdays: str | None = None
    charging_location_2_name: str | None = None
    charging_location_2_active: bool | None = None
    charging_location_2_active_timers: int | None = None
    charging_location_2_reduced_ac_current: bool | None = None
    charging_location_2_auto_release_connector: bool | None = None
    charging_location_2_timer_1_enabled: bool | None = None
    charging_location_2_timer_1_time: str | None = None
    charging_location_2_timer_1_weekdays: str | None = None
    charging_location_2_timer_2_enabled: bool | None = None
    charging_location_2_timer_2_time: str | None = None
    charging_location_2_timer_2_weekdays: str | None = None
    charging_location_2_timer_3_enabled: bool | None = None
    charging_location_2_timer_3_time: str | None = None
    charging_location_2_timer_3_weekdays: str | None = None
    charging_location_3_name: str | None = None
    charging_location_3_active: bool | None = None
    charging_location_3_active_timers: int | None = None
    charging_location_3_reduced_ac_current: bool | None = None
    charging_location_3_auto_release_connector: bool | None = None
    charging_location_3_timer_1_enabled: bool | None = None
    charging_location_3_timer_1_time: str | None = None
    charging_location_3_timer_1_weekdays: str | None = None
    charging_location_3_timer_2_enabled: bool | None = None
    charging_location_3_timer_2_time: str | None = None
    charging_location_3_timer_2_weekdays: str | None = None
    charging_location_3_timer_3_enabled: bool | None = None
    charging_location_3_timer_3_time: str | None = None
    charging_location_3_timer_3_weekdays: str | None = None
    charging_location_4_name: str | None = None
    charging_location_4_active: bool | None = None
    charging_location_4_active_timers: int | None = None
    charging_location_4_reduced_ac_current: bool | None = None
    charging_location_4_auto_release_connector: bool | None = None
    charging_location_4_timer_1_enabled: bool | None = None
    charging_location_4_timer_1_time: str | None = None
    charging_location_4_timer_1_weekdays: str | None = None
    charging_location_4_timer_2_enabled: bool | None = None
    charging_location_4_timer_2_time: str | None = None
    charging_location_4_timer_2_weekdays: str | None = None
    charging_location_4_timer_3_enabled: bool | None = None
    charging_location_4_timer_3_time: str | None = None
    charging_location_4_timer_3_weekdays: str | None = None
    charging_location_5_name: str | None = None
    charging_location_5_active: bool | None = None
    charging_location_5_active_timers: int | None = None
    charging_location_5_reduced_ac_current: bool | None = None
    charging_location_5_auto_release_connector: bool | None = None
    charging_location_5_timer_1_enabled: bool | None = None
    charging_location_5_timer_1_time: str | None = None
    charging_location_5_timer_1_weekdays: str | None = None
    charging_location_5_timer_2_enabled: bool | None = None
    charging_location_5_timer_2_time: str | None = None
    charging_location_5_timer_2_weekdays: str | None = None
    charging_location_5_timer_3_enabled: bool | None = None
    charging_location_5_timer_3_time: str | None = None
    charging_location_5_timer_3_weekdays: str | None = None

    # The read itself
    no_data: bool = False
    last_updated_at: Any | None = None
    # Which transport produced the reading, and per field where it came from.
    source_channel: str | None = None
    field_sources: dict[str, str] = field(default_factory=dict)
    companion_writes_enabled: bool | None = None
    companion_app_version: str | None = None
    companion_source_age_s: float | None = None
    # When each deeper screen was last read, by group of values.
    companion_nav_read_at: dict[str, float] = field(default_factory=dict)
    companion_app_synced_at: Any | None = None
    companion_request_state: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the plain dict that the coordinator stores."""
        return asdict(self)
