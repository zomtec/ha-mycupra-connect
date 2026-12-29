# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Constants for MyCupra Connect."""


DOMAIN = "mycupra_connect"


# Config entry keys
CONF_BRAND                    = "brand"
# Every entry is served by the CompanionClient, which reads the brand app on a
# spare phone. Host/port point at the phone; VIN is the car the app shows.
CONF_STRATEGY                 = "strategy"
STRATEGY_COMPANION_ADB        = "companion_adb"
# Every vehicle entity carries this infix in its unique id
# ("{vin}_companion_{key}"). Entity keys never start with "companion_": the
# helper adds the infix, so the reset button's key is "reset_button" and its id
# stays "{vin}_companion_reset_button".
COMPANION_UNIQUE_ID_INFIX     = "companion"
CONF_ADB_HOST                 = "adb_host"
CONF_ADB_PORT                 = "adb_port"
CONF_VIN                      = "vin"
DEFAULT_ADB_PORT              = 5555
# v2.26.0 (ckomma #21) — wall-clock unix time until which the companion channel
# is rate-limited. Persisted so an account lockout survives an HA restart (an
# in-memory backoff clearing on restart is fine for a TCP blip, dangerous for a
# real lockout). Written by the coordinator after a poll; restored at setup.
CONF_COMPANION_RATE_LIMIT_UNTIL = "companion_rate_limit_until"
# Wall-clock time of the last companion command tap, for the gap between them.
CONF_COMPANION_LAST_WRITE_AT = "companion_last_write_at"
# v2.26.0 (C9) — opt-in: also read the charge-target/power/time that live behind
# the charge-detail screen. OFF by default because it TAPS the app to navigate
# there (a forward tap, unlike a plain screen dump); only a user who has
# confirmed the flow on their device should turn it on.
CONF_COMPANION_READ_CHARGE_DETAIL = "companion_read_charge_detail"
# Maximum age of a cached app-screen nav read; not the car's sync age.
COMPANION_NAV_MAX_AGE_S = 24 * 60 * 60

# v2.26.0 (#974) — opt-in: wake the phone display before a poll and put it back
# to sleep afterwards, so a locked/asleep phone shows the app (not the keyguard)
# without needing "Stay awake" on permanently. OFF by default.
CONF_COMPANION_WAKE_SLEEP        = "companion_wake_sleep"
# v4.9.0 (#1552) — opt-in: force-stop (close) the car app after every poll, so
# the next read relaunches it fresh instead of scraping a screen the app left
# cached/stale. Helps on devices where the app freezes its own UI between reads
# (@nekas123's P10). OFF by default: a force-stop makes the next read a cold
# relaunch (slower, and can re-hit the app's backend sync), so a user opts in
# only after confirming the freeze on their own device.
CONF_COMPANION_CLOSE_APP         = "companion_close_app"
# Lock and unlock through the app. Off by default: with a stored S-PIN, whoever can use Home
# Assistant can open the car without a code.
CONF_COMPANION_ALLOW_LOCK        = "companion_allow_lock"
# v2.27.0 (#968) — route the companion channel through the ADB Bridge add-on
# instead of talking ADB to the phone directly. Android 11+ wireless debugging
# needs TLS + pairing, which the pure-python transport cannot do, so a modern
# phone can only be driven via the add-on (it bundles the real adb binary).
# When set, CONF_ADB_HOST/PORT address the ADD-ON, not the phone.
CONF_COMPANION_USE_ADDON         = "companion_use_addon"
CONF_COMPANION_ADDON_TOKEN       = "companion_addon_token"
DEFAULT_COMPANION_ADDON_PORT     = 8129
# v4.4.0 (#968) — companion agent relay. Instead of Home Assistant reaching into
# the phone (ADB directly, or the add-on doing it), a small agent app on the
# phone makes an outbound long-poll to HA and takes its commands from the
# response. That removes wireless-debugging pairing, a fixed phone IP and
# client-isolated Wi-Fi from the requirements in one go. When set, no host/port
# is used at all; the random agent token is the entire binding, and it must be
# at least COMPANION_MIN_TOKEN_LEN characters.
CONF_COMPANION_USE_RELAY         = "companion_use_relay"
CONF_COMPANION_AGENT_TOKEN       = "companion_agent_token"
COMPANION_MIN_TOKEN_LEN          = 32
# v4.4.0 (#968) — the deeper companion nav-read opt-ins. Each one TAPS its way
# through the app to reach values the overview does not carry, so each is off by
# default and separately enabled: the odometer + service countdown on the
# Vehicle Health screen (4.3.2 dropped the odometer from the overview), the
# target/outside temperature on the climate detail, and the parking position,
# which is read from the coordinates in the app's own share link.
CONF_COMPANION_READ_VEHICLE_HEALTH   = "companion_read_vehicle_health"
CONF_COMPANION_READ_CLIMATE_DETAIL   = "companion_read_climate_detail"
# Climate Settings sheet (climate at unlock, automatic window heating, zones):
# one tap deeper than the climate detail, so it has its own opt-in.
CONF_COMPANION_READ_CLIMATE_SETTINGS = "companion_read_climate_settings"
CONF_COMPANION_READ_PARKING_POSITION = "companion_read_parking_position"
# The Departure times screen: each timer's time and on/off switch (read only).
CONF_COMPANION_READ_CHARGING_LOCATIONS = "companion_read_charging_locations"
CONF_COMPANION_READ_DEPARTURE_TIMES = "companion_read_departure_times"
# The Driving data screen: the last trip and the trip since charging/refuelling.
CONF_COMPANION_READ_DRIVING_DATA = "companion_read_driving_data"
# #968 — how often the companion asks the car itself for fresh data, via the
# app's vehicle Settings → "Synchronise now". Separate from CONF_SCAN_INTERVAL,
# which only re-reads the app screen: a sync wakes the car, so it runs on its
# own, slower clock. Minutes, on the settings device's slider; 0 turns it off.
# Off by default and opt-in (each sync wakes the car and spends its request
# budget). The
# 60 min floor caps an opted-in sync at 24 wakes a day (the old 5 min floor
# allowed 288), while still allowing hourly data on top of the app's own
# automatic wake-up every 3 h.
CONF_COMPANION_APP_SYNC_INTERVAL     = "companion_app_sync_interval"
COMPANION_APP_SYNC_OFF               = 0
DEFAULT_COMPANION_APP_SYNC_INTERVAL  = COMPANION_APP_SYNC_OFF
MIN_COMPANION_APP_SYNC_INTERVAL      = 60
MAX_COMPANION_APP_SYNC_INTERVAL      = 240
COMPANION_APP_SYNC_STEP              = 5
CONF_SCAN_INTERVAL            = "scan_interval"
# v1.12.0 (#63) — Read-only mode. When True, the integration creates
# only status sensors + binary sensors (read-only), no switches/buttons/
# locks/numbers/climate that would send commands. Useful for users who
# want vehicle telemetry but no risk of accidental actuation or
# subscription-counting commands.
CONF_READ_ONLY                = "read_only_mode"


# v2.15.0b3 — "hide entities without data" (default ON). When enabled, data
# sensors / binary sensors whose value hasn't arrived are not created, so a
# device isn't flooded with dozens of "unknown" entities. The per-id dynamic
# spawner re-evaluates each poll, so an entity still appears the moment its
# value first arrives. Controls (lock/climate/button/number/switch) are never
# gated. Set False to show every entity regardless of data.
CONF_HIDE_EMPTY_ENTITIES = "hide_empty_entities"

# Display names. Volkswagen is only the reference profile of the companion
# channel and can not be set up.
BRANDS = {
    "volkswagen":     "Volkswagen EU (WeConnect ID)",
    "cupra":          "CUPRA",
}

# Polling interval limits
# 10 minutes by default: VW limits the requests per day.
DEFAULT_SCAN_INTERVAL = 10   # minutes (was 5 — see v1.17.0 reasoning)
MIN_SCAN_INTERVAL     = 5    # minutes (was 3 — quota protection)
# How long a value may be carried from an earlier read before it counts as
# stale.
CONF_STALE_THRESHOLD_HOURS    = "stale_threshold_hours"
DEFAULT_STALE_THRESHOLD_HOURS = 24
MIN_STALE_THRESHOLD_HOURS     = 1
MAX_STALE_THRESHOLD_HOURS     = 168
SCAN_INTERVAL_LIMIT   = 240  # minutes — the highest interval the options and the slider accept


# Tag in the entity ids of new entities, for example sensor.tavascan_adb_battery_level.
# Entity names stay as they are ("Tavascan Battery Level").
COMPANION_NAME_TAG = "ADB"


def vehicle_unique_id(vin: str, key: str) -> str:
    """Unique id of a per-vehicle entity."""
    return f"{vin}_{COMPANION_UNIQUE_ID_INFIX}_{key}"
