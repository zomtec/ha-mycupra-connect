# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Config flow for MyCupra Connect — setup, reconfigure and options."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import secrets
from datetime import UTC, datetime
from typing import Any

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    DeviceSelector,
    DeviceSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import spritmonitor as sm
from ._vol import vol
from .companion.addon_transport import AddOnAdbTransport
from .companion.presets import PRESETS
from .companion.transport import CompanionTransportError, NetworkAdbTransport
from .const import (
    COMPANION_MIN_TOKEN_LEN,
    CONF_ABRP_API_KEY,
    CONF_ABRP_ENABLE,
    CONF_ABRP_USER_TOKEN,
    CONF_ADB_HOST,
    CONF_ADB_PORT,
    CONF_AUTO_UTILITY_METERS,
    CONF_BATTERY_NOMINAL_KWH,
    CONF_BRAND,
    CONF_COMPANION_ADDON_TOKEN,
    CONF_COMPANION_AGENT_TOKEN,
    CONF_COMPANION_CLOSE_APP,
    CONF_COMPANION_USE_ADDON,
    CONF_COMPANION_USE_RELAY,
    CONF_COMPANION_WAKE_SLEEP,
    CONF_DRIVEPULSE_LINKS,
    CONF_ENABLE_REVERSE_GEOCODING,
    CONF_HIDE_EMPTY_ENTITIES,
    CONF_READ_ONLY,
    CONF_SCAN_INTERVAL,
    CONF_SPRITMONITOR,
    CONF_STALE_THRESHOLD_HOURS,
    CONF_STRATEGY,
    CONF_VIN,
    DEFAULT_ADB_PORT,
    DEFAULT_COMPANION_ADDON_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STALE_THRESHOLD_HOURS,
    DOMAIN,
    MAX_STALE_THRESHOLD_HOURS,
    MIN_SCAN_INTERVAL,
    MIN_STALE_THRESHOLD_HOURS,
    SCAN_INTERVAL_LIMIT,
    SPRITMONITOR_BRANDS,
    STRATEGY_COMPANION_ADB,
    is_companion_entry_data,
)
from .coordinator import _self_update_entry
from .utility_meter import any_source_sensor_present

_LOGGER = logging.getLogger(__name__)

BRAND = "cupra"

_INTERVAL_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=MIN_SCAN_INTERVAL,
        max=SCAN_INTERVAL_LIMIT,
        step=1,
        mode=NumberSelectorMode.SLIDER,
        unit_of_measurement="min",
    )
)
_KWH_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=0,
        max=250,
        step=0.1,
        mode=NumberSelectorMode.BOX,
        unit_of_measurement="kWh",
    )
)
_STALE_HOURS_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=MIN_STALE_THRESHOLD_HOURS,
        max=MAX_STALE_THRESHOLD_HOURS,
        step=1,
        mode=NumberSelectorMode.BOX,
        unit_of_measurement="h",
    )
)
_BOOL_SELECTOR = BooleanSelector()
# API keys and tokens are never offered to a password manager.
_SECRET_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off")
)


def _valid_ipv4_port(value: str) -> bool:
    """Return whether *value* is an ``IPv4:port`` pairing address (local validation, #968)."""
    host, sep, port = value.rpartition(":")
    if not sep or not host or not port.isdigit():
        return False
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return 1 <= int(port) <= 65535


class VagConnectConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up and reconfigure a CUPRA that is read through a phone."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Start with the only way to set up a car."""
        return await self.async_step_companion_adb()

    async def async_step_companion_adb(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Set up the companion (ADB) channel.

        Collects the address of the phone and the VIN the app shows, then
        validates the connection by opening ADB and reading the version of the
        app. No credentials are stored: the phone is already signed in.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            host, port, use_addon, addon_token = self._companion_adb_input(user_input)
            # v4.4.0 (#968) — relay mode. The phone's agent app calls Home
            # Assistant, so there is nothing here to dial and nothing to probe:
            # the token IS the binding, so new entries require a long, diverse
            # token. The entry then waits for the agent to check in.
            use_relay = bool(user_input.get(CONF_COMPANION_USE_RELAY))
            agent_token = (user_input.get(CONF_COMPANION_AGENT_TOKEN) or "").strip()
            vin = user_input[CONF_VIN].strip().upper()

            if use_relay:
                valid = len(agent_token) >= COMPANION_MIN_TOKEN_LEN
                reason = "companion_agent_token_too_short"
                if valid and (
                    len(set(agent_token)) < 16
                    or max(agent_token.count(char) for char in set(agent_token))
                    > len(agent_token) // 2
                ):
                    valid, reason = False, "companion_agent_token_weak"
            else:
                valid, reason = await self._companion_check_adb(
                    host, port, use_addon=use_addon, addon_token=addon_token
                )
            if not valid:
                errors["base"] = reason
            else:
                await self.async_set_unique_id(f"companion_{BRAND}_{vin}")
                self._abort_if_unique_id_configured()
                _how = "Companion/Agent" if use_relay else "Companion/ADB"
                title = f"{BRAND.title()} ({_how}) {vin[-6:]}"
                if not PRESETS[BRAND].verified:
                    title += " [alpha, read-only]"
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_STRATEGY: STRATEGY_COMPANION_ADB,
                        CONF_BRAND: BRAND,
                        CONF_ADB_HOST: host,
                        CONF_ADB_PORT: port,
                        CONF_VIN: vin,
                        CONF_COMPANION_USE_ADDON: use_addon,
                        CONF_COMPANION_ADDON_TOKEN: addon_token,
                        CONF_COMPANION_USE_RELAY: use_relay,
                        CONF_COMPANION_AGENT_TOKEN: agent_token,
                    },
                )

        if not hasattr(self, "_companion_agent_token_default"):
            self._companion_agent_token_default = secrets.token_urlsafe(32)
        agent_token_default = (
            user_input.get(
                CONF_COMPANION_AGENT_TOKEN, self._companion_agent_token_default
            )
            if user_input is not None
            else self._companion_agent_token_default
        )
        schema = vol.Schema(
            {
                # Optional since v4.4.0: relay mode never dials the phone, so
                # there is no address to give. Still required for both ADB
                # paths, enforced below with its own error rather than by the
                # schema, so the message can say why.
                vol.Optional(CONF_ADB_HOST, default=""): str,
                vol.Optional(CONF_ADB_PORT, default=DEFAULT_ADB_PORT): int,
                vol.Required(CONF_VIN): str,
                # #968 — on Android 11+ the phone only speaks wireless debugging
                # (TLS + pairing), which the built-in transport cannot do. Tick
                # this and give the ADD-ON's address above instead of the
                # phone's; the add-on holds the phone connection.
                vol.Optional(CONF_COMPANION_USE_ADDON, default=False): bool,
                vol.Optional(CONF_COMPANION_ADDON_TOKEN, default=""): str,
                # v4.4.0 (#968) — the third way to reach the phone, and the only
                # one that needs nothing FROM Home Assistant's side of the
                # network: an agent app on the phone long-polls HA. Tick this,
                # copy the generated token into the agent, and leave the host field
                # as anything (it is unused on this path).
                vol.Optional(CONF_COMPANION_USE_RELAY, default=False): bool,
                vol.Optional(
                    CONF_COMPANION_AGENT_TOKEN,
                    default=agent_token_default,
                ): str,
            }
        )
        return self.async_show_form(
            step_id="companion_adb",
            data_schema=schema,
            errors=errors,
        )

    @staticmethod
    def _companion_adb_input(
        user_input: dict[str, Any],
    ) -> tuple[str, int, bool, str]:
        """Return host, port, use_addon and addon_token of a submitted form."""
        host = (user_input.get(CONF_ADB_HOST) or "").strip()
        use_addon = bool(user_input.get(CONF_COMPANION_USE_ADDON))
        addon_token = (user_input.get(CONF_COMPANION_ADDON_TOKEN) or "").strip()
        # The add-on serves its API on its own port, so a user who ticked
        # the box and left the ADB default in place gets the right one.
        default_port = DEFAULT_COMPANION_ADDON_PORT if use_addon else DEFAULT_ADB_PORT
        port = int(user_input.get(CONF_ADB_PORT) or default_port)
        if use_addon and port == DEFAULT_ADB_PORT:
            port = DEFAULT_COMPANION_ADDON_PORT
        return host, port, use_addon, addon_token

    async def _companion_check_adb(
        self, host: str, port: int, *, use_addon: bool, addon_token: str
    ) -> tuple[bool, str]:
        """Check the input and then the connection; returns (ok, error_key)."""
        if not host:
            return False, "companion_host_required"
        if use_addon and not addon_token:
            # The bridge permits tokenless access, but new setups must
            # authenticate its phone-shell endpoint. Existing entries keep
            # the transport's optional-token contract on reload.
            return False, "companion_addon_token_required"
        return await self._companion_probe(
            host, port, use_addon=use_addon, addon_token=addon_token
        )

    async def _companion_probe(
        self,
        host: str,
        port: int,
        *,
        use_addon: bool = False,
        addon_token: str = "",
    ) -> tuple[bool, str]:
        """Open ADB and read the app version; returns (ok, error_key)."""
        transport: NetworkAdbTransport
        if use_addon:
            # host/port address the add-on; it owns the phone connection, so
            # there is no local RSA key involved.
            transport = AddOnAdbTransport(host, port, token=addon_token)
        else:
            adbkey = self.hass.config.path(".storage", "mycupra_connect_adbkey")
            transport = NetworkAdbTransport(host, port, adbkey)
        try:
            await transport.connect()
            version = await transport.current_app_version(PRESETS[BRAND].package)
        except CompanionTransportError as err:
            _LOGGER.warning("Companion ADB probe failed: %s", type(err).__name__)
            # v2.26.0 — a bare "InvalidCommandError" is the fingerprint of
            # Android 11+ "wireless debugging": the pure-python transport reaches
            # the port but it speaks TLS + pairing, which adb-shell cannot. Point
            # the user at the companion add-on rather than a generic "no connect".
            if "InvalidCommandError" in str(err):
                return False, "companion_needs_addon"
            return False, "companion_cannot_connect"
        except Exception as err:
            _LOGGER.warning("Companion ADB probe error: %s", type(err).__name__)
            if type(err).__name__ == "InvalidCommandError":
                return False, "companion_needs_addon"
            return False, "companion_cannot_connect"
        finally:
            await transport.close()
        if version is None:
            return False, "companion_app_not_found"
        return True, ""

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Change how Home Assistant reaches the phone of a companion entry.

        Brand and VIN make up the unique id and stay as they are.
        """
        entry = self._get_reconfigure_entry()
        if entry.data.get(CONF_COMPANION_USE_RELAY):
            return self.async_abort(reason="companion_agent_no_address")

        errors: dict[str, str] = {}
        if user_input is not None:
            host, port, use_addon, addon_token = self._companion_adb_input(user_input)
            # The form does not show the stored token, so empty means unchanged.
            addon_token = (
                addon_token or entry.data.get(CONF_COMPANION_ADDON_TOKEN) or ""
            )
            valid, reason = await self._companion_check_adb(
                host,
                port,
                use_addon=use_addon,
                addon_token=addon_token,
            )
            if valid:
                new_data = {
                    **entry.data,
                    CONF_ADB_HOST: host,
                    CONF_ADB_PORT: port,
                    CONF_COMPANION_USE_ADDON: use_addon,
                    CONF_COMPANION_ADDON_TOKEN: addon_token,
                }
                coordinator = getattr(entry, "runtime_data", None)
                if coordinator is None:
                    self.hass.config_entries.async_update_entry(entry, data=new_data)
                else:
                    # Keeps the update listener from polling the old address
                    # while the reload below takes the entry down.
                    _self_update_entry(coordinator, data=new_data)
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")
            errors["base"] = reason

        current = entry.data if user_input is None else user_input
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ADB_HOST, default=current.get(CONF_ADB_HOST, "")
                ): str,
                vol.Required(
                    CONF_ADB_PORT, default=current.get(CONF_ADB_PORT, DEFAULT_ADB_PORT)
                ): int,
                vol.Optional(
                    CONF_COMPANION_USE_ADDON,
                    default=bool(current.get(CONF_COMPANION_USE_ADDON)),
                ): bool,
                vol.Optional(CONF_COMPANION_ADDON_TOKEN, default=""): _SECRET_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> VagConnectOptionsFlow:
        """Return options flow handler."""
        return VagConnectOptionsFlow(config_entry)


class VagConnectOptionsFlow(config_entries.OptionsFlow):
    """Handle the options of an entry."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry
        # Options stashed while a sub-step runs.
        self._oobd_pending_options: dict[str, Any] = {}
        self._ocp_pending_options: dict[str, Any] = {}
        self._osm_pending_options: dict[str, Any] = {}
        # What the first Spritmonitor step read.
        self._osm_token: str = ""
        self._osm_targets: list[Any] = []

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Show the settings and branch into the sub-step that was ticked."""
        errors: dict[str, str] = {}
        if user_input is not None:
            # An emptied text field is missing from the input. Store it as empty,
            # otherwise the old value stays in the entry.
            for key in (CONF_ABRP_API_KEY, CONF_ABRP_USER_TOKEN):
                user_input.setdefault(key, "")
            # ABRP: with the master switch on, both keys must be set, else the
            # sender can't authenticate and would stay silently dormant.
            if user_input.get(CONF_ABRP_ENABLE) and not (
                (user_input.get(CONF_ABRP_API_KEY) or "").strip()
                and (user_input.get(CONF_ABRP_USER_TOKEN) or "").strip()
            ):
                errors["base"] = "abrp_credentials_required"
            else:
                return await self._save(user_input)

        return self.async_show_form(
            step_id="init", data_schema=self._init_schema(), errors=errors
        )

    async def _save(
        self, user_input: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Store the options, or keep them until a ticked sub-step is done."""
        # The action switches are popped before any branch can return, so none
        # of them is ever stored as an option.
        link_obd = user_input.pop("link_obd_source", False)
        remove_obd = user_input.pop("remove_obd_source", False)
        pair = user_input.pop("companion_pair", False)
        spritmonitor = user_input.pop("spritmonitor_setup", False)
        # Applied right here: a sub-step below returns early, and the request
        # must not be lost with it.
        if remove_obd and CONF_DRIVEPULSE_LINKS in self._config_entry.data:
            data = {**self._config_entry.data}
            data.pop(CONF_DRIVEPULSE_LINKS)
            self.hass.config_entries.async_update_entry(self._config_entry, data=data)
            self.hass.async_create_task(
                self.hass.config_entries.async_reload(self._config_entry.entry_id)
            )
        if spritmonitor and self._spritmonitor_possible():
            self._osm_pending_options = dict(user_input)
            return await self.async_step_spritmonitor()
        if pair and self._companion_addon_entry():
            self._ocp_pending_options = dict(user_input)
            return await self.async_step_companion_pair()
        if link_obd:
            self._oobd_pending_options = dict(user_input)
            return await self.async_step_link_obd_source()
        return self.async_create_entry(title="", data=user_input)

    def _init_schema(self) -> Any:
        """Return the settings form, filled with the stored values."""
        data = self._config_entry.data
        options = self._config_entry.options

        def current(key: str, default: Any) -> Any:
            """Options, then data: the update listener folds options into data."""
            return options.get(key, data.get(key, default))

        def current_text(key: str) -> str:
            value = current(key, "")
            return value if isinstance(value, str) else ""

        schema: dict[Any, Any] = {
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=current(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): _INTERVAL_SELECTOR,
            vol.Optional(
                CONF_BATTERY_NOMINAL_KWH, default=current(CONF_BATTERY_NOMINAL_KWH, 0)
            ): _KWH_SELECTOR,
            vol.Optional(
                CONF_STALE_THRESHOLD_HOURS,
                default=current(
                    CONF_STALE_THRESHOLD_HOURS, DEFAULT_STALE_THRESHOLD_HOURS
                ),
            ): _STALE_HOURS_SELECTOR,
            vol.Optional(
                CONF_ENABLE_REVERSE_GEOCODING,
                default=current(CONF_ENABLE_REVERSE_GEOCODING, False),
            ): _BOOL_SELECTOR,
            vol.Optional(
                CONF_READ_ONLY, default=current(CONF_READ_ONLY, False)
            ): _BOOL_SELECTOR,
            vol.Optional(
                CONF_HIDE_EMPTY_ENTITIES,
                default=current(CONF_HIDE_EMPTY_ENTITIES, True),
            ): _BOOL_SELECTOR,
            vol.Optional(
                CONF_ABRP_ENABLE, default=current(CONF_ABRP_ENABLE, False)
            ): _BOOL_SELECTOR,
            vol.Optional(
                CONF_ABRP_API_KEY,
                description={"suggested_value": current_text(CONF_ABRP_API_KEY)},
            ): _SECRET_SELECTOR,
            vol.Optional(
                CONF_ABRP_USER_TOKEN,
                description={"suggested_value": current_text(CONF_ABRP_USER_TOKEN)},
            ): _SECRET_SELECTOR,
            vol.Optional(
                CONF_COMPANION_WAKE_SLEEP,
                default=current(CONF_COMPANION_WAKE_SLEEP, False),
            ): _BOOL_SELECTOR,
            vol.Optional(
                CONF_COMPANION_CLOSE_APP,
                default=current(CONF_COMPANION_CLOSE_APP, False),
            ): _BOOL_SELECTOR,
        }
        # Offered only when the step behind the switch can be completed.
        for key, possible in (
            ("link_obd_source", self._obd_link_possible()),
            ("remove_obd_source", bool(data.get(CONF_DRIVEPULSE_LINKS))),
            ("spritmonitor_setup", self._spritmonitor_possible()),
            ("companion_pair", self._companion_addon_entry()),
        ):
            if possible:
                schema[vol.Optional(key, default=False)] = _BOOL_SELECTOR
        # The monthly meters are helpers the user has to remove by hand, so the
        # switch only shows when there is a sensor to wrap.
        vins = self._vins()
        if vins and any_source_sensor_present(self.hass, vins, companion=True):
            schema[
                vol.Optional(
                    CONF_AUTO_UTILITY_METERS,
                    default=current(CONF_AUTO_UTILITY_METERS, False),
                )
            ] = _BOOL_SELECTOR
        return vol.Schema(schema)

    def _vins(self) -> list[str]:
        """Return the cars of the loaded entry."""
        coordinator = getattr(self._config_entry, "runtime_data", None)
        vehicles = getattr(coordinator, "vehicles", None)
        return [str(vin) for vin in vehicles] if isinstance(vehicles, dict) else []

    def _obd_source_device_ids(self) -> set[str]:
        """Device ids of the DrivePulse integration in the device registry."""
        registry = dr.async_get(self.hass)
        ids: set[str] = set()
        # The devices of every DrivePulse entry. Asked per entry, because newer
        # Home Assistant deprecates both older ways: reading
        # ``DeviceEntry.config_entries`` (breaks 2027.10.0) and using
        # ``registry.devices`` as a mapping, ``.values()`` included (breaks
        # 2027.9.0). async_entries_for_config_entry exists unchanged from our
        # minimum 2026.6.0 on.
        for ent in self.hass.config_entries.async_entries("drivepulse"):
            for dev in dr.async_entries_for_config_entry(registry, ent.entry_id):
                ids.add(dev.id)
        # Plus any device that carries a DrivePulse identifier. Iterating
        # ``registry.devices`` is supported on every version, but it yields
        # device ids on 2026.6 (a mapping) and devices on newer versions (a
        # view), hence the untyped local and the lookup for an id.
        registry_devices: Any = registry.devices
        for item in registry_devices:
            device = registry.async_get(item) if isinstance(item, str) else item
            if device is not None and any(
                i[0] == "drivepulse" for i in (device.identifiers or ())
            ):
                ids.add(device.id)
        return ids

    def _obd_link_possible(self) -> bool:
        """Return whether a DrivePulse device and a car both exist."""
        try:
            if not self._obd_source_device_ids():
                return False
        except Exception:
            return False
        return bool(self._vins())

    def _obd_device_linked_elsewhere(self, dev_id: str) -> bool:
        """Return whether another entry of this integration links *dev_id*.

        Two entries would otherwise both take the same dongle's readings, and
        one of the two cars would show the other's.
        """
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other.entry_id == self._config_entry.entry_id:
                continue
            other_links = other.data.get(CONF_DRIVEPULSE_LINKS)
            if isinstance(other_links, dict) and dev_id in other_links.values():
                return True
        return False

    async def async_step_link_obd_source(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pick one of this entry's cars and the OBD device that belongs to it.

        The source knows no VIN, so the pairing is by hand. A device may serve
        only one car; a car has at most one device (a new pick replaces it).
        """
        errors: dict[str, str] = {}
        devices = self._obd_source_device_ids()
        links_raw = self._config_entry.data.get(CONF_DRIVEPULSE_LINKS)
        links: dict[str, str] = dict(links_raw) if isinstance(links_raw, dict) else {}
        if user_input is not None:
            vin = str(user_input.get("vehicle", "")).strip().upper()
            dev_id = str(user_input.get("obd_device", "")).strip()
            if not devices or dev_id not in devices:
                errors["base"] = "no_obd_source"
            elif any(
                v == dev_id and k != vin for k, v in links.items()
            ) or self._obd_device_linked_elsewhere(dev_id):
                errors["base"] = "obd_device_in_use"
            else:
                links[vin] = dev_id
                self.hass.config_entries.async_update_entry(
                    self._config_entry,
                    data={**self._config_entry.data, CONF_DRIVEPULSE_LINKS: links},
                )
                self.hass.async_create_task(
                    self.hass.config_entries.async_reload(self._config_entry.entry_id)
                )
                return self.async_create_entry(
                    title="", data=self._oobd_pending_options
                )
        elif not devices:
            errors["base"] = "no_obd_source"
        vins = self._vins()
        return self.async_show_form(
            step_id="link_obd_source",
            data_schema=vol.Schema(
                {
                    vol.Required("vehicle"): SelectSelector(
                        SelectSelectorConfig(
                            options=vins,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required("obd_device"): DeviceSelector(
                        DeviceSelectorConfig(integration="drivepulse")
                    ),
                }
            ),
            errors=errors,
        )

    def _spritmonitor_possible(self) -> bool:
        """Return whether the brand reports finished sessions and a car exists."""
        if self._config_entry.data.get(CONF_BRAND) not in SPRITMONITOR_BRANDS:
            return False
        return bool(self._vins())

    def _spritmonitor_save(self, stored: dict[str, Any] | None) -> None:
        new_data = {**self._config_entry.data}

        if stored is None:
            new_data.pop(CONF_SPRITMONITOR, None)
        else:
            new_data[CONF_SPRITMONITOR] = stored
        self.hass.config_entries.async_update_entry(self._config_entry, data=new_data)
        self.hass.async_create_task(
            self.hass.config_entries.async_reload(self._config_entry.entry_id)
        )

    async def async_step_spritmonitor(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Ask for the Spritmonitor API token. Empty switches the log off."""
        stored = self._config_entry.data.get(CONF_SPRITMONITOR)
        stored = stored if isinstance(stored, dict) else {}
        errors: dict[str, str] = {}
        if user_input is not None:
            token = str(user_input.get("spritmonitor_token") or "").strip()
            if not token:
                # No token: nothing is sent for any car of this entry.
                self._spritmonitor_save(None)
                return self.async_create_entry(title="", data=self._osm_pending_options)
            result, targets = await sm.async_targets(
                async_get_clientsession(self.hass), token=token
            )
            if result is sm.Result.REJECTED:
                errors["base"] = "spritmonitor_token_refused"
            elif result is sm.Result.APP_REFUSED:
                errors["base"] = "spritmonitor_app_refused"
            elif result is not sm.Result.OK:
                errors["base"] = "spritmonitor_unreachable"
            elif not targets:
                errors["base"] = "spritmonitor_no_tank"
            else:
                self._osm_token = token
                self._osm_targets = targets
                return await self.async_step_spritmonitor_vehicle()
        return self.async_show_form(
            step_id="spritmonitor",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        "spritmonitor_token",
                        description={"suggested_value": str(stored.get("token") or "")},
                    ): _SECRET_SELECTOR,
                }
            ),
            errors=errors,
        )

    async def async_step_spritmonitor_vehicle(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """One car: whether it sends, and to which Spritmonitor vehicle.

        Like the OBD link, one car per pass. Switching a car on, or moving it
        to another Spritmonitor vehicle, starts from now: charges before that
        are never sent.
        """
        stored = self._config_entry.data.get(CONF_SPRITMONITOR)
        stored = stored if isinstance(stored, dict) else {}
        cars_raw = stored.get("cars")
        cars: dict[str, Any] = dict(cars_raw) if isinstance(cars_raw, dict) else {}
        targets = {target.key: target for target in self._osm_targets}
        vins = self._vins()
        if user_input is not None:
            vin = str(user_input.get("vehicle", "")).strip().upper()
            send = bool(user_input.get("spritmonitor_send", False))
            target = targets.get(str(user_input.get("spritmonitor_vehicle", "")))
            if vin in vins:
                if send and target is not None:
                    before = cars.get(vin)
                    same = isinstance(before, dict) and (
                        f"{before.get('vehicle')}:{before.get('tank')}" == target.key
                    )
                    since = (
                        before.get("since")
                        if same and isinstance(before, dict) and before.get("since")
                        else datetime.now(tz=UTC).isoformat()
                    )
                    cars[vin] = {**target.as_dict(), "since": since}
                else:
                    cars.pop(vin, None)
            self._spritmonitor_save({"token": self._osm_token, "cars": cars})
            return self.async_create_entry(title="", data=self._osm_pending_options)
        first_vin = vins[0] if vins else ""
        current = cars.get(first_vin) if isinstance(cars.get(first_vin), dict) else None
        current_key = (
            f"{current.get('vehicle')}:{current.get('tank')}" if current else ""
        )
        default_target = current_key if current_key in targets else next(iter(targets))
        return self.async_show_form(
            step_id="spritmonitor_vehicle",
            data_schema=vol.Schema(
                {
                    vol.Required("vehicle", default=first_vin): SelectSelector(
                        SelectSelectorConfig(
                            options=vins, mode=SelectSelectorMode.DROPDOWN
                        )
                    ),
                    vol.Optional(
                        "spritmonitor_send", default=current is not None or not cars
                    ): _BOOL_SELECTOR,
                    vol.Required(
                        "spritmonitor_vehicle", default=default_target
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=key, label=target.label)
                                for key, target in targets.items()
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )

    def _companion_addon_entry(self) -> bool:
        """Return whether the entry reaches the phone via the add-on."""
        data = self._config_entry.data
        return bool(
            is_companion_entry_data(data) and data.get(CONF_COMPANION_USE_ADDON)
        )

    async def async_step_companion_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Hand a wireless-debugging pairing code to the ADB Bridge add-on.

        #968 — the HA Supervisor writes the add-on's options only at start, so
        pairing through the add-on's options needs a restart. This forwards the
        six-digit code (and the pairing IPv4:port when the add-on knows more than
        one endpoint) straight to the running add-on's /pair, so no restart is
        needed. The code and address are validated locally, sent once, and NEVER
        stored in the entry or logged; on accept the user watches the companion
        status sensor for the outcome.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            code = (user_input.get("pairing_code") or "").strip()
            address = (user_input.get("pairing_address") or "").strip()
            if not (code.isdigit() and len(code) == 6):
                errors["pairing_code"] = "companion_pair_code_invalid"
            elif address and not _valid_ipv4_port(address):
                errors["pairing_address"] = "companion_pair_address_invalid"
            else:
                data = self._config_entry.data
                host = (data.get(CONF_ADB_HOST) or "").strip()
                port = int(data.get(CONF_ADB_PORT) or DEFAULT_COMPANION_ADDON_PORT)
                token = data.get(CONF_COMPANION_ADDON_TOKEN) or ""
                transport = AddOnAdbTransport(host, port, token=token)
                try:
                    await transport.pair(code, address)
                except CompanionTransportError as err:
                    # Only the exception TYPE is logged — its text can carry an
                    # IP or serial, and the code/address never go near the log.
                    _LOGGER.debug(
                        "Companion pairing request failed (%s)", type(err).__name__
                    )
                    errors["base"] = "companion_pair_failed"
                else:
                    # Accepted; the add-on pairs in the background. Persist only
                    # the settings that were in flight — never the code/address.
                    return self.async_create_entry(
                        title="", data=self._ocp_pending_options
                    )
                finally:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(transport.close(), timeout=5)

        return self.async_show_form(
            step_id="companion_pair",
            data_schema=vol.Schema(
                {
                    vol.Required("pairing_code"): str,
                    vol.Optional("pairing_address", default=""): str,
                }
            ),
            errors=errors,
        )
