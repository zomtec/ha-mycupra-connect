# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Config flow for MyCupra Connect — setup, reconfigure and options."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import secrets
from typing import Any

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from ._vol import vol
from .companion.addon_transport import AddOnAdbTransport
from .companion.presets import PRESETS
from .companion.transport import CompanionTransportError, NetworkAdbTransport
from .const import (
    COMPANION_MIN_TOKEN_LEN,
    CONF_ADB_HOST,
    CONF_ADB_PORT,
    CONF_BRAND,
    CONF_COMPANION_ADDON_TOKEN,
    CONF_COMPANION_AGENT_TOKEN,
    CONF_COMPANION_CLOSE_APP,
    CONF_COMPANION_USE_ADDON,
    CONF_COMPANION_USE_RELAY,
    CONF_COMPANION_WAKE_SLEEP,
    CONF_HIDE_EMPTY_ENTITIES,
    CONF_READ_ONLY,
    CONF_SCAN_INTERVAL,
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
    STRATEGY_COMPANION_ADB,
)
from .coordinator import _self_update_entry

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
# Tokens are never offered to a password manager.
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
        # Options stashed while the pairing step runs.
        self._ocp_pending_options: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Show the settings and branch into the pairing step if it was ticked."""
        if user_input is not None:
            # The switch starts a step and is never stored as an option.
            pair = user_input.pop("companion_pair", False)
            if pair and self._companion_addon_entry():
                self._ocp_pending_options = dict(user_input)
                return await self.async_step_companion_pair()
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(step_id="init", data_schema=self._init_schema())

    def _init_schema(self) -> Any:
        """Return the settings form, filled with the stored values."""
        data = self._config_entry.data
        options = self._config_entry.options

        def current(key: str, default: Any) -> Any:
            """Options, then data: the update listener folds options into data."""
            return options.get(key, data.get(key, default))

        schema: dict[Any, Any] = {
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=current(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): _INTERVAL_SELECTOR,
            vol.Optional(
                CONF_STALE_THRESHOLD_HOURS,
                default=current(
                    CONF_STALE_THRESHOLD_HOURS, DEFAULT_STALE_THRESHOLD_HOURS
                ),
            ): _STALE_HOURS_SELECTOR,
            vol.Optional(
                CONF_READ_ONLY, default=current(CONF_READ_ONLY, False)
            ): _BOOL_SELECTOR,
            vol.Optional(
                CONF_HIDE_EMPTY_ENTITIES,
                default=current(CONF_HIDE_EMPTY_ENTITIES, True),
            ): _BOOL_SELECTOR,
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
        if self._companion_addon_entry():
            schema[vol.Optional("companion_pair", default=False)] = _BOOL_SELECTOR
        return vol.Schema(schema)

    def _companion_addon_entry(self) -> bool:
        """Return whether the entry reaches the phone via the add-on."""
        return bool(self._config_entry.data.get(CONF_COMPANION_USE_ADDON))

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
