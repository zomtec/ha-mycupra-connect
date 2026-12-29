# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MyCupra Connect — reads and controls a CUPRA through the My CUPRA app on a phone."""

from __future__ import annotations

import logging
from typing import TypeAlias

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from ._vol import vol

from .const import (
    CONF_BRAND,
    DOMAIN,
)
from .coordinator import (
    VagConnectCoordinator,
    entry_settings_fingerprint,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.DEVICE_TRACKER,
    Platform.SWITCH,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.LOCK,
    # v1.16.0 (#26) — Klima-Timer / Departure-Timer editing UI.
    # Adds time entities ``time.{auto}_departure_timer_X`` for each of
    # the three timers per VIN. Reuses existing
    # ``mycupra_connect.set_departure_timer`` service in async_set_value.
    Platform.TIME,
]

SERVICE_VIN_SCHEMA = vol.Schema({vol.Required("vin"): cv.string})
# v2.10.0 unified action dispatcher (``execute_vehicle_action``).
# Maps the user-facing action key (services.yaml) to the coordinator method.
EXECUTE_VEHICLE_ACTION_MAP: dict[str, str] = {
    "lock":                 "async_lock",
    "unlock":               "async_unlock",
    "start_climatisation":  "async_start_climatisation",
    "stop_climatisation":   "async_stop_climatisation",
    "start_charging":       "async_start_charging",
    "stop_charging":        "async_stop_charging",
    "start_window_heating": "async_start_window_heating",
    "stop_window_heating":  "async_stop_window_heating",
}

VagConnectConfigEntry: TypeAlias = ConfigEntry[VagConnectCoordinator]

def _get_coordinator(hass: HomeAssistant, vin: str) -> VagConnectCoordinator | None:
    """Return the coordinator that owns *vin*, or None if not found.

    v2.2.0 — historically wrapped in ``hasattr(entry, "runtime_data")``
    as defensive fallback when we still partially used ``hass.data[DOMAIN]``.
    Since every code-path now writes ``entry.runtime_data`` in
    ``async_setup_entry`` we can rely on it being present whenever the
    entry is loaded — HA guarantees this attribute exists for any entry
    that has reached ``LOADED`` state. ``getattr(entry, "runtime_data", None)``
    keeps the check defensive against not-yet-loaded entries (e.g.
    `_get_coordinator` called during a startup race) without the older
    `hasattr` overhead.
    """
    found = _get_coordinators(hass, vin)
    return found[0] if found else None


def _get_coordinators(hass: HomeAssistant, vin: str) -> list[VagConnectCoordinator]:
    """Every loaded coordinator that owns *vin*, in config-entry order.

    One car can sit in several entries, e.g. a read-only EU Data Act entry and a
    companion (ADB) entry; a command must go to the one that can send it.
    """
    found: list[VagConnectCoordinator] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        coordinator: VagConnectCoordinator | None = getattr(
            entry, "runtime_data", None
        )
        if coordinator is not None and vin in coordinator.vehicles:
            found.append(coordinator)
    return found


async def async_setup_entry(hass: HomeAssistant, entry: VagConnectConfigEntry) -> bool:
    """Set up a MyCupra Connect config entry."""
    coordinator = VagConnectCoordinator(hass, entry)

    if not await coordinator.async_setup():
        # The class of the error is in the log; the phone, its app or the add-on
        # can come back at any time, so Home Assistant keeps retrying.
        raise ConfigEntryNotReady(
            "The phone could not be reached. Check the log for the reason.",
            translation_domain=DOMAIN,
            translation_key="phone_unreachable",
        )

    coordinator.async_set_updated_data(dict(coordinator.vehicles))
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    if not hass.services.has_service(DOMAIN, "lock"):
        _register_services(hass)

    _LOGGER.info("MyCupra Connect ready: %d vehicle(s)", len(coordinator.vehicles))
    return True


def _register_services(hass: HomeAssistant) -> None:
    """Register all MyCupra Connect action services."""

    def _coord(vin: str) -> VagConnectCoordinator:
        c = _get_coordinator(hass, vin)
        if c is None:
            raise ServiceValidationError(
                f"Vehicle '…{vin[-6:]}' not found.",
                translation_domain=DOMAIN,
                translation_key="vehicle_not_found",
            )
        return c

    def _coord_writeable(vin: str) -> VagConnectCoordinator:
        """v1.13.0 (#63 Phase 2) — like _coord but blocks if read-only.

        Service-call-side enforcement so YAML automations can't bypass
        the entity-side read-only filter (Phase 1 only blocked entity
        creation; raw service calls still went through).
        """
        c = _coord(vin)
        # The same car in a read-only entry and a writable one: use the
        # writable one instead of failing on whichever entry was set up first.
        c = next(
            (o for o in _get_coordinators(hass, vin) if not o.is_read_only()), c
        )
        if c.is_read_only():
            # "Disable the option" is wrong advice when the brand's app screens
            # are not verified for commands: say so instead (#543).
            if c.is_structural_read_only():
                raise ServiceValidationError(
                    "Commands through this brand's app are not verified yet.",
                    translation_domain=DOMAIN,
                    translation_key="read_only_app_unverified",
                )
            raise ServiceValidationError(
                "Read-only mode is enabled. Disable it in the integration "
                "options to send vehicle commands.",
                translation_domain=DOMAIN,
                translation_key="read_only_mode_active",
            )
        return c

    async def _handle_lock(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_lock(call.data["vin"])

    async def _handle_unlock(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_unlock(call.data["vin"])

    async def _handle_start_clim(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_start_climatisation(call.data["vin"])

    def _resolve_device_to_vin(device_id: str) -> str:
        """v2.10.0 - map an HA device_id to the VIN it represents.

        The integration registers each vehicle with identifier
        ``(DOMAIN, vin)`` (see ``entity_base.VagBaseEntity.device_info``).
        Service handlers that use the ``device`` selector take a
        device_id and must resolve back to the VIN before dispatching
        to the coordinator.

        Raises ``ServiceValidationError`` with the standard
        ``vehicle_not_found`` translation key when the device is
        unknown or does not carry a VAG identifier.
        """
        registry = dr.async_get(hass)
        device = registry.async_get(device_id)
        if device is None:
            raise ServiceValidationError(
                f"Device '{device_id}' not found.",
                translation_domain=DOMAIN,
                translation_key="vehicle_not_found",
            )
        for ident_domain, ident_value in device.identifiers:
            if ident_domain == DOMAIN:
                return str(ident_value)
        raise ServiceValidationError(
            f"Device '{device_id}' is not a MyCupra Connect vehicle.",
            translation_domain=DOMAIN,
            translation_key="vehicle_not_found",
        )

    async def _handle_start_climate_control(call: ServiceCall) -> None:
        """Start the climate control, optionally with a new temperature."""
        vin = _resolve_device_to_vin(str(call.data["device_id"]))
        coord = _coord_writeable(vin)
        temp_c = call.data.get("temp_c")
        await coord.async_start_climate_control(
            vin,
            temp_c=float(temp_c) if temp_c is not None else None,
        )

    async def _handle_stop_clim(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_stop_climatisation(call.data["vin"])

    async def _handle_start_charge(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_start_charging(call.data["vin"])

    async def _handle_stop_charge(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_stop_charging(call.data["vin"])

    async def _handle_start_window(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_start_window_heating(call.data["vin"])

    async def _handle_stop_window(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_stop_window_heating(call.data["vin"])

    async def _handle_set_target_soc(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_set_target_soc(
            call.data["vin"], int(call.data["target"])
        )

    async def _handle_set_clim_temp(call: ServiceCall) -> None:
        await _coord_writeable(call.data["vin"]).async_set_climatisation_temperature(
            call.data["vin"], float(call.data["temperature"])
        )

    async def _handle_set_departure_timer(call: ServiceCall) -> None:
        coord = _coord_writeable(call.data["vin"])
        await coord.async_set_departure_timer(
            call.data["vin"],
            int(call.data["timer_id"]),
            call.data["enabled"] if "enabled" in call.data else None,
            call.data.get("departure_time"),
            call.data.get("recurring_on"),
            one_off_day=call.data.get("one_off_day"),
        )

    async def _handle_refresh(_call: ServiceCall) -> None:
        """Read the app again on every phone. Does not wake the car."""
        for entry in hass.config_entries.async_entries(DOMAIN):
            if hasattr(entry, "runtime_data"):
                await entry.runtime_data.async_request_refresh()

    for name, handler, schema in [
        ("lock",                           _handle_lock,                SERVICE_VIN_SCHEMA),
        ("unlock",                         _handle_unlock,              SERVICE_VIN_SCHEMA),
        ("start_climatisation",            _handle_start_clim,          SERVICE_VIN_SCHEMA),
        ("stop_climatisation",             _handle_stop_clim,           SERVICE_VIN_SCHEMA),
        ("start_charging",                 _handle_start_charge,        SERVICE_VIN_SCHEMA),
        ("stop_charging",                  _handle_stop_charge,         SERVICE_VIN_SCHEMA),
        ("start_window_heating",           _handle_start_window,        SERVICE_VIN_SCHEMA),
        ("stop_window_heating",            _handle_stop_window,         SERVICE_VIN_SCHEMA),
        ("refresh_vehicle",                _handle_refresh,             vol.Schema({})),
        ("set_target_soc",                 _handle_set_target_soc,
            vol.Schema({
                vol.Required("vin"):    str,
                vol.Required("target"): vol.All(vol.Coerce(int), vol.Range(20, 100)),
            })),
        ("set_climatisation_temperature",  _handle_set_clim_temp,
            vol.Schema({
                vol.Required("vin"):         str,
                vol.Required("temperature"): vol.All(vol.Coerce(float), vol.Range(16, 30)),
            })),
        ("set_departure_timer",            _handle_set_departure_timer,
            vol.Schema({
                vol.Required("vin"):            cv.string,
                vol.Required("timer_id"):       vol.All(vol.Coerce(int), vol.In([1, 2, 3])),
                vol.Optional("enabled"):        cv.boolean,
                vol.Optional("departure_time"): cv.string,
                # v2.0.0 (Big-Bang) — weekly preheat schedule. Each
                # element must be one of the ISO weekday names
                # (UPPER-case canonical, the client also accepts
                # mixed-case inputs).
                vol.Optional("recurring_on"):   vol.All(
                    cv.ensure_list, [cv.string]
                ),
                vol.Optional("one_off_day"):    cv.string,
            })),
        # Uses the device selector instead of a VIN.
        ("start_climate_control",          _handle_start_climate_control,
            vol.Schema({
                vol.Required("device_id"):                cv.string,
                vol.Optional("temp_c"):
                    vol.All(vol.Coerce(float), vol.Range(15, 30)),
            })),
    ]:
        hass.services.async_register(DOMAIN, name, handler, schema)

    # v2.10.0 unified execute_vehicle_action dispatcher.
    # Pattern observed in arjenvrh/audi_connect_ha v2.1.0: instead of
    # the user scrolling through 10+ separate per-action services in
    # the Lovelace service picker, expose ONE service with an action
    # dropdown. The per-action services above stay registered for
    # backwards-compat, so existing automations that already call
    # ``mycupra_connect.lock``, etc. keep working unchanged.
    #
    # The service is device-targeted (uses ``device_id``, not ``vin``)
    # to fit the HA Lovelace UX. We resolve device_id to VIN via the
    # device registry. Every MyCupra Connect device is keyed by
    # ``identifiers={(DOMAIN, vin)}`` (see ``entity_base.device_info``)
    # so the resolution is a single registry lookup.
    async def _handle_execute_vehicle_action(call: ServiceCall) -> None:
        device_id: str = call.data["device_id"]
        action: str = call.data["action"]

        method_name = EXECUTE_VEHICLE_ACTION_MAP.get(action)
        if method_name is None:
            # vol.In(...) on the schema would already reject this, but
            # guard defensively in case the schema is loosened later.
            raise HomeAssistantError(f"Unknown action: {action}")

        vin = _resolve_device_to_vin(device_id)
        # _coord_writeable enforces both vehicle-known + read-only-mode
        # gates, identical to the per-action services so behaviour is
        # bit-for-bit equivalent.
        coordinator = _coord_writeable(vin)
        method = getattr(coordinator, method_name)
        await method(vin)

    hass.services.async_register(
        DOMAIN,
        "execute_vehicle_action",
        _handle_execute_vehicle_action,
        schema=vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("action"):    vol.In(list(EXECUTE_VEHICLE_ACTION_MAP.keys())),
        }),
    )


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    entry: VagConnectConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """#1429 — let the user delete a device Home Assistant shows as "Delete".

    Without this hook HA hides the "Delete" button for every device of the
    integration. A device may go only when it cannot come back on the next
    poll: its VIN is neither in this entry's pushed data nor in its vehicle
    cache.

    A car that still delivers data is kept (``False``) even when switched off:
    a car without a device is polled again at once (``_active_vins``), so
    deleting it would bring it back with all entities and lose the
    deactivation. The account-level settings device, any device without an
    identifier of this domain and everything while the entry is not loaded
    (and so cannot be judged) are kept as well.
    """
    own = {str(i) for d, i in device_entry.identifiers if d == DOMAIN}
    if not own or f"{entry.entry_id}_settings" in own:
        return False
    coordinator: VagConnectCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return False
    live = {str(v) for v in (coordinator.data or {})} | {
        str(v) for v in coordinator.vehicles
    }
    return not (own & live)


async def async_unload_entry(hass: HomeAssistant, entry: VagConnectConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: VagConnectCoordinator | None = getattr(entry, "runtime_data", None)
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok and coordinator is not None:
        await coordinator.async_shutdown()

    if not hass.config_entries.async_entries(DOMAIN):
        for svc in hass.services.async_services_for_domain(DOMAIN):
            hass.services.async_remove(DOMAIN, svc)

    return bool(unload_ok)


async def _async_update_listener(
    hass: HomeAssistant, entry: VagConnectConfigEntry
) -> None:
    """Handle options changes — reload only when the brand changes.

    scan_interval is applied live: _poll_loop re-reads it on every iteration. A
    full reload is only triggered when the brand changes. Companion wake/sleep and
    close-app flags are pushed to the live transport instead: a reload would
    build a new channel with no write-interval memory.
    """
    coordinator: VagConnectCoordinator | None = getattr(entry, "runtime_data", None)

    # v4.7.10 (#465, toglo) — ignore our OWN entry writes. The coordinator
    # writes its bookkeeping back into the entry via ``_self_update_entry``;
    # treating that as a user settings change would fire a refresh, which drives
    # the next write -> a self-sustaining refresh loop. When the live
    # entry still matches the fingerprint the coordinator recorded for its last
    # write, this update carried no user change: skip the refresh (and the
    # soft-update) entirely. A genuine options save (e.g. the scan interval) yields a different fingerprint and falls through to reload/soft-apply
    # exactly as before.
    self_fp = getattr(coordinator, "_self_entry_write_fp", None)
    if self_fp is not None and self_fp == entry_settings_fingerprint(
        entry.data, entry.options
    ):
        _LOGGER.debug(
            "MyCupra Connect: entry update was our own persistence write "
            "(no settings change) — skipping refresh"
        )
        return

    # Fields that require a full reload
    _RELOAD_KEYS = {CONF_BRAND}
    options: dict = dict(entry.options) if entry.options else {}

    changed = {
        k for k in _RELOAD_KEYS
        if entry.data.get(k) != options.get(k, entry.data.get(k))
    }

    if changed:
        _LOGGER.info("MyCupra Connect: config changed (%s) — reloading", changed)
        await hass.config_entries.async_reload(entry.entry_id)
    else:
        # Soft update: merge options into entry data so coordinator picks them up
        new_data: dict = {**dict(entry.data), **options}
        hass.config_entries.async_update_entry(entry, data=new_data, options={})
        if coordinator:
            _LOGGER.debug(
                "MyCupra Connect: settings applied live (no restart needed)"
            )
            apply_flags = getattr(coordinator, "_apply_companion_transport_flags", None)
            if callable(apply_flags):
                try:
                    await apply_flags()
                except Exception:  # noqa: BLE001 — never break a settings save
                    _LOGGER.debug("companion transport flags re-apply skipped", exc_info=True)
            # Trigger one immediate refresh so users see the effect
            await coordinator.async_request_refresh()
