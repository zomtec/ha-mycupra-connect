# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Constants for MyCupra Connect."""


DOMAIN = "mycupra_connect"


# Config entry keys
CONF_BRAND                    = "brand"
CONF_USERNAME                 = "username"
CONF_PASSWORD                 = "password"
CONF_SPIN                     = "spin"
# v3.0.0-alpha — companion (ADB) channel. A config entry whose CONF_STRATEGY is
# "companion_adb" is served by the CompanionClient over network ADB instead of
# a CARIAD network client. Host/port point at the spare phone; VIN is the car
# the phone's app shows. EXPERIMENTAL, opt-in from the hub menu.
CONF_STRATEGY                 = "strategy"
STRATEGY_COMPANION_ADB        = "companion_adb"
# A companion entry often sits next to a cloud or EU Data Act entry for the
# same car. Its vehicle entities carry this infix in their unique id
# ("{vin}_companion_{key}") so the two entries never claim the same id; with a
# bare "{vin}_{key}" the entry set up second lost every shared entity (battery
# level, ranges, doors locked, currently charging, …) to HA's duplicate check.
COMPANION_UNIQUE_ID_INFIX     = "companion"
# Set in a companion entry's data once its registered ids were moved to that
# namespace; its value is the version of that move (see __init__.py). Entity
# keys never start with "companion_": the helper adds the infix, so the reset
# button's key is "reset_button" and its id stays "{vin}_companion_reset_button".
CONF_COMPANION_UID_NAMESPACE  = "companion_uid_namespace"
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
# budget); setup writes 0 into companion entries that have no value yet. The
# 60 min floor caps an opted-in sync at 24 wakes a day (the old 5 min floor
# allowed 288), while still allowing hourly data on top of the app's own
# automatic wake-up every 3 h.
CONF_COMPANION_APP_SYNC_INTERVAL     = "companion_app_sync_interval"
COMPANION_APP_SYNC_OFF               = 0
DEFAULT_COMPANION_APP_SYNC_INTERVAL  = COMPANION_APP_SYNC_OFF
MIN_COMPANION_APP_SYNC_INTERVAL      = 60
MAX_COMPANION_APP_SYNC_INTERVAL      = 240
COMPANION_APP_SYNC_STEP              = 5
# v2.17.5 (#759) — optional per-VIN S-PIN overrides: {vin: spin}. When a
# vehicle has no entry here the shared CONF_SPIN is used, so existing
# single-S-PIN setups are unchanged. Set via the Options flow.
CONF_SPIN_BY_VIN              = "spin_by_vin"
CONF_SCAN_INTERVAL            = "scan_interval"
CONF_ENABLE_REVERSE_GEOCODING = "enable_reverse_geocoding"
# Optional nameplate NET battery capacity (kWh). VW never reports it and even the
# official app does not derive State of Health, so we cannot guess it (a single
# model name maps to several battery options). When the user supplies it we
# publish battery_soh_pct = current max capacity / nominal. 0 / unset = no SoH.
CONF_BATTERY_NOMINAL_KWH      = "battery_nominal_kwh"
# Optional fuel-tank capacity (litres) — lets a litres-only source (acpp
# plug&play) derive a fuel-level percentage. 0 = off (litres only).
CONF_FUEL_TANK_CAPACITY       = "fuel_tank_capacity"
# #2293 - opt-in local copies of the manufacturer render pictures under
# ``/config/www/vehicles``. Default OFF: Home Assistant serves ``www/`` at
# ``/local/`` WITHOUT authentication, so anyone who can reach the instance can
# fetch the files. The image entities never read them (they serve the remote URL
# through HA's authenticated image proxy); the copies only feed the
# ``local_path`` attribute for hand-written dashboard cards. When off, nothing is
# written and this entry's own earlier copies are removed at setup.
CONF_CACHE_RENDER_IMAGES      = "cache_render_images"
# v1.12.0 (#63) — Read-only mode. When True, the integration creates
# only status sensors + binary sensors (read-only), no switches/buttons/
# locks/numbers/climate that would send commands. Useful for users who
# want vehicle telemetry but no risk of accidental actuation or
# subscription-counting commands.
CONF_READ_ONLY                = "read_only_mode"


# Opt-in (default OFF): auto-provision monthly utility_meter helpers (charged
# energy kWh + odometer km) per vehicle. Persistent config-entry helpers the user
# must remove themselves, so never created silently — see utility_meter.py.
CONF_AUTO_UTILITY_METERS             = "auto_utility_meters"


# Opt-in link between one of this entry's cars and a device of the separate
# DrivePulse integration (a generic OBD2 dongle that reports through a phone
# app). Stored as a ``{VIN: device_id}`` map, set by hand in the options flow:
# DrivePulse deliberately carries no VIN, so nothing can match the two
# automatically. A linked device's last trip reading is held and merged as the
# lowest read source (see ``_HELD_PUSH_SOURCES`` in ``cariad/_channel_merge``).
# Empty or absent means the feature is off and nothing about a poll changes.
CONF_DRIVEPULSE_LINKS            = "drivepulse_links"
# How long a held reading may still be merged after it was captured. A parked
# car's tank does not change, so this is generous; it exists so a reading from
# a dongle that was unplugged weeks ago stops being presented.
DRIVEPULSE_HOLD_S: int = 7 * 24 * 3600

# v2.15.0b3 — "hide entities without data" (default ON). When enabled, data
# sensors / binary sensors whose value hasn't arrived are not created, so a
# device isn't flooded with dozens of "unknown" entities. The per-id dynamic
# spawner re-evaluates each poll, so an entity still appears the moment its
# value first arrives. Controls (lock/climate/button/number/switch) are never
# gated. Set False to show every entity regardless of data.
CONF_HIDE_EMPTY_ENTITIES = "hide_empty_entities"

# v2.15.5 — OPTIONAL ABRP (A Better Routeplanner) live-telemetry push.
# Three opt-in option fields grouped with the other CONF_ENABLE_PUSH_*
# flags. ALL default-dormant: with the enable flag off (or no api_key /
# token) the ABRP sender makes ZERO outbound calls, exactly like the
# other opt-in push features.
#
# CONF_ABRP_ENABLE      — master switch. Default False. When False the
#                         abrp_data_changed binary sensor is not created
#                         and the abrp_send service is a no-op unless
#                         given inline credentials.
# CONF_ABRP_API_KEY     — developer/partner key issued by iternio (per
#                         integration, NOT per user). The user pastes one
#                         they registered with iternio — we deliberately do
#                         NOT ship/hardcode a key (hardcoding one we don't
#                         own would be impersonation + bakes a non-owned
#                         secret into an AGPL public repo). Empty = required
#                         from the service call instead.
# CONF_ABRP_USER_TOKEN  — per-VIN user token from the ABRP app
#                         (Settings → car → Live Data → Generic). Stored as
#                         a {vin: token} dict so multi-VIN accounts each
#                         carry their own token. A bare string is also
#                         accepted (single-VIN convenience) and applied to
#                         every VIN.
# SECURITY: neither value is ever logged — see abrp.redact().
CONF_ABRP_ENABLE              = "abrp_enable"
CONF_ABRP_API_KEY            = "abrp_api_key"
CONF_ABRP_USER_TOKEN         = "abrp_user_token"

# Spritmonitor.de charging log — OPTIONAL, default off. Stored in entry.data as
# {"token": <the user's Spritmonitor API token>, "cars": {vin: target}}, where
# a target names the Spritmonitor vehicle + electricity tank and the moment
# sending was switched on for that car (no backfill). A car without a target
# sends nothing; with no token nothing is sent at all. Set in the options
# ("Spritmonitor.de charging log"), never logged. See spritmonitor.py.
CONF_SPRITMONITOR             = "spritmonitor"
# The brands whose backend reports finished charging sessions with their
# energy (recent_charging_sessions). Volkswagen EU and Audi only report live
# values, so they stay out until a session record is confirmed for them.
SPRITMONITOR_BRANDS: tuple[str, ...] = ("cupra",)

# Display names. Volkswagen is only the reference profile of the companion
# channel and can not be set up.
BRANDS = {
    "volkswagen":     "Volkswagen EU (WeConnect ID)",
    "cupra":          "CUPRA",
}

# v2.8.0 quick-win B — native-app deeplink schemes per brand. Used by
# the mycupra_connect.open_app service to emit an event that dashboards can
# subscribe to in order to open the brand's mobile app on iOS/Android.
# Values sourced from each brand's published intent-filter scheme
# (Android AndroidManifest.xml + iOS Info.plist CFBundleURLSchemes).
# Map of brand -> base URL; the action is appended as a path segment
# if the app supports it (the dashboard card decides whether to keep
# or strip the action based on platform behaviour).
#
# v2.10.0 — verification status: the smali extractions in _private/ carry
# qmauth + x_headers + oauth client_ids + token URLs but not the URI scheme
# strings (those live in AndroidManifest.xml + iOS Info.plist, not in the
# decompiled bytecode). Until a fresh manifest sweep is added the schemes
# stay as published in each brand's launcher metadata + community deeplink
# reports. The schemes open the apps reliably; the action path appended
# after ``://`` may not always land on the expected screen — the dashboard
# card falls back to opening the app's home screen on path-mismatch.
# v2.17.1 (#666 fresh APK sweep) — schemes corrected from the shipping DEX.
# The old values (wecharge/myseat/mycupra/myporsche/vwapp) were launcher
# guesses that don't match each app's registered deep-link scheme.
DEEPLINK_SCHEMES: dict[str, str] = {
    "volkswagen":    "weconnect://",       # DEX: We Connect 4.0.3 (was wecharge://)
    "cupra":         "cupra://",           # DEX: My CUPRA 2.18.1 (was mycupra://)
}

# Polling interval limits
# v1.17.0 — defaults raised after community research (pycupra
# README + upstream/homeassistant-pycupra release notes): the
# MyCupra/MySeat portal has a per-day API call limit of ~1,500 across
# the official mobile app + integrations. Default 5 min = 288 polls/day
# already eats ~20% of the daily budget BEFORE the official app even
# logs in. Pycupra recommends ≥ 600 s (10 min) by default, ≥ 900 s
# (15 min) when push is enabled. Min raised from 3 min → 5 min.
# Existing entries with explicit lower values are not coerced upward
# at upgrade — only the default for fresh installs changes.
DEFAULT_SCAN_INTERVAL = 10   # minutes (was 5 — see v1.17.0 reasoning)
MIN_SCAN_INTERVAL     = 5    # minutes (was 3 — quota protection)
# #2209 - how old the car's capture stamp may get before "Data stale" and the
# portal health state "Stale" switch on. 8 x scan interval stays on top.
CONF_STALE_THRESHOLD_HOURS    = "stale_threshold_hours"
# #1917 - 24 h since the maintainer's decision of 2026-12-01 (was 72 h, set in
# #2209): a 47 h old capture on a Q6 still read as fresh. An explicit value
# the user saved is kept; the stale-data Repair keeps its own 72 h floor.
DEFAULT_STALE_THRESHOLD_HOURS = 24
MIN_STALE_THRESHOLD_HOURS     = 1
MAX_STALE_THRESHOLD_HOURS     = 168
SCAN_INTERVAL_LIMIT   = 240  # minutes — the highest interval the options and the slider accept


# Tag in the entity ids of new companion entities, so sensor.tiguan_adb_battery_level
# can't be mistaken for the cloud entry's sensor.tiguan_battery_level of the same
# car. Entity names stay as they are ("Tiguan Battery Level").
COMPANION_NAME_TAG = "ADB"


def vehicle_unique_id(vin: str, key: str, *, companion: bool = False) -> str:
    """Unique id of a per-vehicle entity; companion entries get their own namespace."""
    if companion:
        return f"{vin}_{COMPANION_UNIQUE_ID_INFIX}_{key}"
    return f"{vin}_{key}"


def is_companion_entry_data(data: object) -> bool:
    """True if a config entry's ``data`` mapping describes a companion (ADB) entry."""
    get = getattr(data, "get", None)
    return bool(callable(get) and get(CONF_STRATEGY) == STRATEGY_COMPANION_ADB)
