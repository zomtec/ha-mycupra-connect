# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coordinator for MyCupra Connect: reads the brand app on the phone and sends its commands."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import threading
from typing import Any

from aiohttp import ClientConnectorError, ClientPayloadError, ServerDisconnectedError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_BRAND,
    CONF_READ_ONLY,
    CONF_SCAN_INTERVAL,
    CONF_STALE_THRESHOLD_HOURS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STALE_THRESHOLD_HOURS,
    MAX_STALE_THRESHOLD_HOURS,
    MIN_STALE_THRESHOLD_HOURS,
    DOMAIN,
)
from homeassistant.helpers import device_registry as dr
from .cariad._channel_merge import annotate_provenance
from .cariad._error_reporter import ErrorRingBuffer, record_error
from .cariad._reporter_pipeline import (
    ensure_error_reporter_issue,
)
from .cariad._util import mask_vin
from .cariad.models import VehicleData

_LOGGER = logging.getLogger(__name__)


_ENUM_OPTIONS: dict[str, frozenset[str]] | None = None


def _enum_options_by_data_key() -> dict[str, frozenset[str]]:
    """Each enum sensor's data key mapped to the states it will accept.

    Read from the sensor descriptors themselves rather than restated here, so an
    enum sensor added later is covered without anyone having to remember a second
    list — the completeness of this map is the whole point of it. ``sensor``
    imports this module, so the import is deferred and the result cached.
    """
    global _ENUM_OPTIONS  # noqa: PLW0603
    if _ENUM_OPTIONS is None:
        from .sensor import SENSOR_DESCRIPTIONS  # noqa: PLC0415

        # Bound to locals before the test, deliberately: a truthiness check on
        # ``getattr(desc, "options", None)`` does not narrow ``desc.options``
        # for the type checker, because it is a different expression. Strict
        # mypy rejected the comprehension form for exactly that reason.
        mapping: dict[str, frozenset[str]] = {}
        for desc in SENSOR_DESCRIPTIONS:
            options = getattr(desc, "options", None)
            data_key = getattr(desc, "data_key", None)
            if options and data_key:
                mapping[data_key] = frozenset(options)
        _ENUM_OPTIONS = mapping
    return _ENUM_OPTIONS


def normalize_enum_states(data: dict[str, Any]) -> None:
    """Fold every enum-sensor value in ``data`` onto its declared options.

    #1739 (@awood-ops) — Home Assistant does not degrade an out-of-vocabulary
    enum state to "unavailable"; it refuses to add the entity at all, with
    ``Error adding entity … provides state value 'X', which is not in the list of
    options``. So a value that misses by case costs the whole sensor.

    This has to run on **every** path that reaches the entities, not only on a
    poll. The cache restore during setup hands a stored snapshot straight to the
    platforms so they show recorded values instead of sitting unknown, and it
    deliberately does not enrich — enrichment only runs on a poll that parsed
    vehicle data. Since ``VEHICLE_CACHE_VERSION`` has never been bumped, a
    snapshot written before a given normaliser existed is still loaded verbatim
    today. That combination is how an upper-case ``DISCONNECTED`` reached an
    options list of two lower-case tokens on 5.1.3, at setup, before any poll.

    Folding to ``None`` rather than guessing is deliberate: an unrecognised token
    means we do not know the state, and inventing one would be worse than an
    unavailable sensor. All five options lists are lower-case, which is checked
    by a test so this ``lower()`` cannot quietly start destroying a value.

    """
    for key, allowed in _enum_options_by_data_key().items():
        value = data.get(key)
        if value is None:
            continue
        folded = str(value).strip().lower()
        data[key] = folded if folded in allowed else None


def _is_selfhealing_poll_error(err: object) -> bool:
    """True for a poll error that must NOT be escalated to the public Error
    Reporter, because it self-heals and is not our bug.

    #2649 — the companion channel reads a real phone over the network: the phone
    asleep, the app backgrounded, the screen secured or the ADB connection gone
    are environmental, and the channel already backs off by itself. The same goes
    for a network error on the way to the add-on. A defect in OUR code raises its
    own type (ValueError, KeyError, a bare RuntimeError, …) and still reports.
    """
    from .companion.transport import CompanionTransportError  # noqa: PLC0415

    return isinstance(
        err,
        (
            CompanionTransportError,
            ClientConnectorError,
            ServerDisconnectedError,
            ClientPayloadError,
            TimeoutError,
        ),
    )

# v2.17.2 (#666) — how long an optimistically-set command value is held across
# polls before the backend state is trusted again. Long enough to cover a
# couple of poll cycles (VW reflects a command in ~10-60 s), short enough that a
# command that silently didn't take effect self-corrects within a few minutes.
_OPTIMISTIC_HOLD_SECONDS = 150.0


# Minimum interval enforced by Audi/VW connector (Sekunden)
_CC_MIN_INTERVAL_S = 180
# #968 — after "Synchronise now", wait this long before re-reading the app: the
# app says the car takes "a few minutes" to answer.
_APP_SYNC_READBACK_S = 180.0


# Per-VIN failure tolerance before marking the vehicle unavailable.
# Pattern from `mitch-dc/volkswagen_we_connect_id` #215: a single failed
# poll should not flip every entity on the vehicle to "unavailable" because
# the VAG backend is intermittently flaky (especially weekends and during
# software maintenance windows). Three consecutive failures is the same
# threshold the official We Connect ID app uses before showing an offline
# state to the user.
_FAILURE_TOLERANCE = 3

# Stale-cache window: even after exceeding the failure tolerance, keep
# reporting the vehicle as available if we have data younger than this
# window. Pattern from `skodaconnect/homeassistant-myskoda` #731: users
# strongly prefer "old but visible" over "unavailable" — automations
# triggered by the last known state are still useful, and the user can see
# from `last_updated_at` that the data is stale. 6 hours covers normal
# weekend backend outages without serving truly outdated data.
_STALE_CACHE_WINDOW = timedelta(hours=6)


# v1.13.0 (#63 Phase 2) — per-VIN per-command-class lock timeout.
# Holds the lock no longer than this many seconds before falling back
# (typical CARIAD command roundtrip is 10-30s; 60s is a safe upper bound
# even for slow weekend backend windows).
_COMMAND_LOCK_TIMEOUT = 60.0


def evcc_charge_status(data: dict[str, Any]) -> str | None:
    """v2.22.0 — normalized IEC-61851 charge status for the evcc connector.

    evcc's custom-vehicle ``status`` reads only the FIRST character and raises
    on anything it doesn't recognise, so this returns strictly one of:
      ``"A"`` — unplugged, ``"B"`` — plugged (idle), ``"C"`` — charging.

    Returns ``None`` (field left unset → no phantom sensor) only for cars that
    report NO charging data at all (combustion). Any car with charging data
    always gets a valid A/B/C. See docs/EVCC.md.
    """
    if (
        data.get("plug_connected") is None
        and data.get("is_charging") is None
        and not data.get("charging_state")
    ):
        return None
    if data.get("is_charging") or data.get("charging_state") == "conservationCharging":
        return "C"
    if data.get("plug_connected"):
        return "B"
    return "A"


def entry_settings_fingerprint(
    data: Any | None, options: Any | None
) -> str:
    """v4.7.10 (#465, toglo) — a stable content hash of an entry's (data,
    options) pair, used by ``_async_update_listener`` to tell a coordinator-owned
    persistence write (rotated vw.de/MBB cookies+tokens, kickoff/state
    bookkeeping) apart from a genuine user options save. Sorted-key JSON so key
    order never matters; ``dict(...)`` coerces HA's read-only MappingProxy;
    ``default=str`` tolerates the odd non-JSON value; SHA-256 so no cookie or
    token material ever lingers in the stored fingerprint or a log line."""
    try:
        blob = json.dumps(
            {"data": dict(data or {}), "options": dict(options or {})},
            sort_keys=True, default=str,
        )
    except (TypeError, ValueError):
        blob = repr((sorted(dict(data or {}).items(), key=lambda kv: kv[0]),
                     sorted(dict(options or {}).items(), key=lambda kv: kv[0])))
    return hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def _self_update_entry(
    coordinator: Any, *, data: Any | None = None, options: Any | None = None
) -> None:
    """v4.7.10 (#465, toglo) — the single funnel for EVERY coordinator-owned
    entry write. It records the fingerprint of the resulting (data, options)
    state BEFORE the write so ``_async_update_listener`` recognises our own
    write and skips its settings-changed refresh. Without this, each poll's
    cookie/token rotation looked like a user settings save -> the listener
    called ``async_request_refresh`` -> the next poll rotated again -> a
    self-sustaining ~10-16 s refresh loop that hammered identity.vwgroup.io
    and flip-flopped the Datenquelle sensors. Race-free: HA fires update
    listeners as tasks AFTER the write, so every pending listener observes
    this final state and matches (last write wins). Args mirror
    ``async_update_entry``: pass ``data`` and/or ``options``; whichever is
    omitted is left untouched (its current value seeds the fingerprint)."""
    # Module-level on purpose: the kickoff/persist paths are exercised in tests
    # through SimpleNamespace stand-ins for ``self`` that carry no methods.
    entry = coordinator.entry
    # getattr: test stand-ins for ``entry`` may carry only ``data``.
    new_data = getattr(entry, "data", {}) if data is None else data
    new_options = getattr(entry, "options", {}) if options is None else options
    coordinator._self_entry_write_fp = entry_settings_fingerprint(new_data, new_options)
    kwargs: dict[str, Any] = {}
    if data is not None:
        kwargs["data"] = data
    if options is not None:
        kwargs["options"] = options
    coordinator.hass.config_entries.async_update_entry(entry, **kwargs)


class VagConnectCoordinator(DataUpdateCoordinator):
    """Coordinates vehicle data read from the brand app on the companion phone.

    update_interval=None — polling is handled by _poll_loop(), not HA scheduler.
    Updates flow: companion client → _poll_loop → async_set_updated_data → Entities.
    """

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        """Initialise coordinator."""
        self.entry = entry
        self._started = False
        self._was_available: bool = True  # tracks availability for log_when_unavailable
        self._cariad_client: Any = None
        # v4.7.10 (#465, toglo) — fingerprint of the (data, options) state of the
        # LAST entry write WE originated (via ``_self_update_entry``). The update
        # listener compares the live entry against this and skips its
        # settings-changed refresh when they match, so our own
        # persistence writes can't drive a self-sustaining refresh loop. None
        # until we've written once; never cleared (a genuine user change yields a
        # different fingerprint, so a stale value can never suppress a real save).
        self._self_entry_write_fp: str | None = None

        # Owns the per-VIN per-command-class locks.
        from ._command_dispatcher import CommandDispatcher  # noqa: PLC0415
        self._dispatcher = CommandDispatcher(self)

        # Thread-safe dict for vehicle data
        self.vehicles: dict[str, Any] = {}
        self._vehicles_lock = threading.Lock()
        # v2.17.2 (#666) — optimistic-command hold: {vin: {key: (value, expiry)}}.
        # Keeps an optimistically-set value in place across polls until the
        # backend confirms it or the window elapses, so a command's UI effect
        # doesn't snap back for the ~10-60 s VW takes to reflect it.
        self._optimistic_hold: dict[str, dict[str, tuple[Any, float]]] = {}

        # Per-VIN poll success tracking — entities use this for availability
        # so a single failing vehicle doesn't blank out the others.
        self.vehicle_success: dict[str, bool] = {}
        # Per-VIN consecutive-failure counter (v1.8.7). Reset to 0 on every
        # successful poll. Used by ``is_vehicle_available`` to apply
        # ``_FAILURE_TOLERANCE`` before flipping availability — prevents
        # single-poll flicker from breaking automations.
        self.vehicle_failure_count: dict[str, int] = {}

        # Per-VIN timestamp of the last successful poll (v1.8.7). Used by
        # ``is_vehicle_available`` together with ``_STALE_CACHE_WINDOW`` to
        # keep entities visible during transient backend outages. Also
        # exposed in diagnostics so users can see how stale the cached
        # state is.
        self.vehicle_last_good_at: dict[str, datetime] = {}
        # v1.9.0 — Error Reporter ring buffer (last 20 captured exceptions).
        # Surfaced via the ``error_reporter_count`` sensor and the
        # ``error_reporter_findings`` HA repair issue. Bounded so memory
        # and the diagnostics export size stay predictable.
        self.error_buffer: ErrorRingBuffer = ErrorRingBuffer()

        # b14 (experimental) — state-transition detector feeding the named-trigger
        # platform (trigger.py). No-op until a trigger subscribes; fed ONLY on the
        # real data push (async_set_updated_data(data), not the optimistic echoes).
        from .trigger_detect import VehicleTransitionDetector  # noqa: PLC0415

        self._transition_detector = VehicleTransitionDetector()

        # update_interval=None: no HA-level polling
        # Updates arrive reactively via _on_cc_update → async_set_updated_data
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=None,
        )

    def register_transition_listener(
        self,
        event_key: str,
        vin: str | None,
        callback: Callable[[dict[str, Any]], None],
    ) -> Callable[[], None]:
        """b14 (experimental) — subscribe to a vehicle state-transition event
        (e.g. ``started_charging``), optionally scoped to one VIN. Used by the
        named-trigger platform; returns an unsubscribe callable."""
        return self._transition_detector.register(event_key, vin, callback)

    async def async_setup(self) -> bool:
        """Set up the phone. Any error is logged and reported as a failed setup."""
        try:
            return await self._async_connect_phone()
        except Exception as err:  # noqa: BLE001
            # The message can carry the phone's address, so only the class (and
            # the names an ImportError failed on, #1858) goes to the log.
            _detail = ""
            if isinstance(err, ImportError):
                _parts = [p for p in (err.name, getattr(err, "name_from", None)) if p]
                if _parts:
                    _detail = " [failed import: " + " -> ".join(_parts) + "]"
            _LOGGER.error(
                "MyCupra Connect setup failed: %s%s", type(err).__name__, _detail
            )
            return False

    async def _async_connect_phone(self) -> bool:
        """Connect to the phone and prepare the first read."""
        import time  # noqa: PLC0415

        from .companion import CompanionClient  # noqa: PLC0415
        from .const import (  # noqa: PLC0415
            CONF_ADB_HOST,
            CONF_ADB_PORT,
            CONF_VIN,
            DEFAULT_ADB_PORT,
        )

        from .const import (  # noqa: PLC0415
            CONF_COMPANION_ADDON_TOKEN,
            CONF_COMPANION_AGENT_TOKEN,
            CONF_COMPANION_CLOSE_APP,
            CONF_COMPANION_READ_CHARGE_DETAIL,
            CONF_COMPANION_READ_CLIMATE_DETAIL,
            CONF_COMPANION_READ_CLIMATE_SETTINGS,
            CONF_COMPANION_READ_DEPARTURE_TIMES,
            CONF_COMPANION_READ_CHARGING_LOCATIONS,
            CONF_COMPANION_READ_DRIVING_DATA,
            CONF_COMPANION_READ_PARKING_POSITION,
            CONF_COMPANION_READ_VEHICLE_HEALTH,
            CONF_COMPANION_USE_ADDON,
            CONF_COMPANION_USE_RELAY,
            CONF_COMPANION_WAKE_SLEEP,
        )

        brand = self.entry.data[CONF_BRAND]

        def _companion_opt(key: str) -> bool:
            """Companion opt-ins are set at setup and editable in options."""
            return bool(
                self.entry.options.get(key, self.entry.data.get(key, False))
            )

        # v4.4.0 (#968) — each deeper nav path carries its own opt-in, so a
        # user who wants the odometer does not silently also get a walk
        # through the navigation screens for the parking position.
        _nav_opt_ins = {
            name
            for name, key in (
                ("charge_detail", CONF_COMPANION_READ_CHARGE_DETAIL),
                ("vehicle_health", CONF_COMPANION_READ_VEHICLE_HEALTH),
                ("climate_detail", CONF_COMPANION_READ_CLIMATE_DETAIL),
                ("climate_settings", CONF_COMPANION_READ_CLIMATE_SETTINGS),
                ("departure_times", CONF_COMPANION_READ_DEPARTURE_TIMES),
                ("charging_locations", CONF_COMPANION_READ_CHARGING_LOCATIONS),
                ("driving_data", CONF_COMPANION_READ_DRIVING_DATA),
                ("parking_position", CONF_COMPANION_READ_PARKING_POSITION),
            )
            if _companion_opt(key)
        }
        # v4.4.0 (#968) — relay mode: the phone's agent app calls US. Build
        # its broker before the client so the endpoint is live by the time
        # the first poll waits for the agent to check in.
        _relay_broker = None
        if bool(self.entry.data.get(CONF_COMPANION_USE_RELAY, False)):
            from .companion.relay import register_relay  # noqa: PLC0415

            _relay_broker = register_relay(
                self.hass,
                self.entry.entry_id,
                str(self.entry.data.get(CONF_COMPANION_AGENT_TOKEN, "") or ""),
            )
        self._cariad_client = CompanionClient(
            brand=brand,
            vin=self.entry.data[CONF_VIN],
            host=self.entry.data[CONF_ADB_HOST],
            port=self.entry.data.get(CONF_ADB_PORT, DEFAULT_ADB_PORT),
            adbkey_path=self.hass.config.path(".storage", "mycupra_connect_adbkey"),
            time_fn=time.monotonic,
            # v4.4.0 — options THEN data (the convention elsewhere in this
            # file). The Options flow writes to entry.options, so reading
            # only entry.data left both companion toggles inert unless they
            # had been set during initial setup — a user who ticked "read
            # charge detail" afterwards saw nothing happen (#968).
            read_charge_detail=_companion_opt(CONF_COMPANION_READ_CHARGE_DETAIL),
            wake_sleep=_companion_opt(CONF_COMPANION_WAKE_SLEEP),
            close_app=_companion_opt(CONF_COMPANION_CLOSE_APP),
            lock_allowed=self.companion_lock_allowed,
            # #968 — when set, host/port above address the ADB Bridge
            # add-on rather than the phone (Android 11+ wireless debugging
            # needs the real adb binary, which the add-on bundles).
            use_addon=bool(
                self.entry.data.get(CONF_COMPANION_USE_ADDON, False)
            ),
            addon_token=str(
                self.entry.data.get(CONF_COMPANION_ADDON_TOKEN, "") or ""
            ),
            relay_broker=_relay_broker,
            nav_opt_ins=_nav_opt_ins,
        )
        # v2.26.0 (ckomma #21) — re-apply a rate-limit backoff persisted
        # before a restart, so an account lockout is not cleared just by
        # restarting HA.
        from .const import (  # noqa: PLC0415
            CONF_COMPANION_LAST_WRITE_AT,
            CONF_COMPANION_RATE_LIMIT_UNTIL,
        )
        _rl = self.entry.data.get(CONF_COMPANION_RATE_LIMIT_UNTIL)
        if _rl and hasattr(self._cariad_client, "restore_rate_limit"):
            self._cariad_client.restore_rate_limit(float(_rl))
        # Likewise the last command time, so a restart cannot shorten the
        # minimum gap between commands.
        _lw = self.entry.data.get(CONF_COMPANION_LAST_WRITE_AT)
        if _lw and hasattr(self._cariad_client, "restore_last_write"):
            self._cariad_client.restore_last_write(float(_lw))

        from homeassistant.helpers.storage import Store  # noqa: PLC0415

        # Restore the last-known-good vehicle snapshot so
        # entities show their recorded values immediately on restart (not
        # "unknown" until the first poll completes), and a first-poll outage
        # still has a cache to fall back to. Best-effort; never blocks setup.
        from homeassistant.helpers.json import JSONEncoder  # noqa: PLC0415
        from .cariad.vehicle_cache import (  # noqa: PLC0415
            VEHICLE_CACHE_VERSION,
            vehicle_cache_key,
        )
        self._vehicle_store: Store[dict[str, Any]] = Store(
            self.hass,
            VEHICLE_CACHE_VERSION,
            vehicle_cache_key(self.entry.entry_id),
            encoder=JSONEncoder,
        )
        try:
            cached = await self._vehicle_store.async_load()
        except Exception:  # noqa: BLE001
            cached = None
        _identity_ok = True
        if isinstance(cached, dict):
            from .cariad.vehicle_cache import account_identity_hash  # noqa: PLC0415
            # #1878 — only resurrect the VEHICLE snapshot (SoC / position / …)
            # when it belongs to THIS entry's current account. A reauth onto a
            # different account keeps the same entry id, so the stored snapshot
            # would otherwise carry the old account's values. Discard ONLY on a
            # present-and-different stored fingerprint; an absent one (a pre-#1878
            # snapshot) is kept and backfilled on the next save, so no existing
            # cache is wiped once on upgrade.
            from .const import CONF_VIN  # noqa: PLC0415
            _stored_identity = cached.get("identity_hash")
            _current_identity = account_identity_hash(
                self.entry.data.get(CONF_VIN)
            )
            if _stored_identity is not None and _stored_identity != _current_identity:
                _identity_ok = False
                _LOGGER.info(
                    "MyCupra Connect: discarding the cached vehicle snapshot "
                    "for %s — it belongs to a different account than this "
                    "re-authenticated entry (#1878).", brand,
                )
        if _identity_ok and cached and isinstance(cached.get("vehicles"), dict):
            _restored_vins: list[str] = []
            with self._vehicles_lock:
                for vin, vdata in cached["vehicles"].items():
                    if vin == "_meta" or vin in self.vehicles:
                        continue
                    if isinstance(vdata, dict):
                        restored = dict(vdata)
                        restored["_restored"] = True
                        restored["_poll_failed"] = False
                        normalize_enum_states(restored)  # #1739 — see docstring
                        self.vehicles[vin] = restored
                        _restored_vins.append(vin)
            # #6 — seed the last-known-good time from the snapshot's own save
            # time so the availability gate tolerates a first failed poll after
            # a restart instead of blanking every entity, even though a valid
            # cached snapshot is loaded (entity_base requires last_good).
            self._seed_last_good_from_snapshot(cached.get("saved_at"), _restored_vins)
            self._seed_companion_synced_at(_restored_vins)
            _LOGGER.debug(
                "MyCupra Connect portal-safety: restored %d cached vehicle(s) "
                "for %s", len(self.vehicles), brand,
            )

        await self._cariad_client.authenticate()
        vins = await self._cariad_client.get_vehicles()
        # #1628 — a car no longer served by this entry leaves the snapshot.
        self._prune_absent_vehicles(set(map(str, vins)), brand)

        # Skip vehicles the user has disabled in HA.
        vins = self._active_vins(vins)
        # #968 companion startup — a companion read is a full app-screen walk
        # (plus every enabled nav-read opt-in), so awaiting it here held
        # config-entry setup, and HA startup, open for minutes. Setup only
        # connects + enumerates; the restored snapshot (or a bare placeholder
        # on a first-ever setup) stands until the poll loop's immediate first
        # read in the background.
        self._seed_companion_placeholders(vins)

        self._started = True
        found = len(self.vehicles)
        _LOGGER.info("MyCupra Connect: setup complete — %d vehicle(s)", found)

        # #968 companion startup — setup skipped the first read, so the first
        # tick runs at once, but only after setup itself has returned.
        self.hass.async_create_background_task(
            self._poll_loop(first_immediate=True),
            f"{DOMAIN}_poll",
            eager_start=False,
        )
        # #968 — the entry also asks the car itself for fresh data, on its
        # own clock (the poll above only re-reads the app).
        self._companion_background_task(
            self._companion_app_sync_loop(), f"{DOMAIN}_app_sync"
        )
        return found > 0

    # Provenance marker of the original project (its-me-prash), kept as it was.
    _PROVENANCE_WATCHDOG = "watchdog_silentauth_provenance_n2vpw9c3_2026"

    def _primary_channel_name(self) -> str:
        """v2.15.0b1 (C1) — label for the primary channel, for merge provenance.

        The primary is the command-capable (or first-configured) channel; it
        stays highest priority in the merge so read-only supplementary channels
        only ever fill gaps."""
        # The companion reads the brand's app, not its cloud: name the
        # transport (ADB / relay) the client reports, never the brand.
        token = getattr(self._cariad_client, "_source_channel", None)
        return token if isinstance(token, str) and token else "companion_adb"

    def _compute_channel_status(
        self, vin: str, data: dict[str, Any]
    ) -> dict[str, dict[str, Any]]:
        """Per-source connectivity status for the connectivity binary_sensors: for
        each armed data channel, whether it is currently contributing values
        (active) vs armed-but-idle (standby), how many readings it owns of the total,
        and when it last contributed."""
        field_sources = data.get("field_sources")
        if not isinstance(field_sources, dict):
            field_sources = {}
        last = getattr(self, "_channel_last_active", None)
        if not isinstance(last, dict):
            last = {}
            self._channel_last_active = last
        vin_last: dict[str, str] = last.setdefault(vin, {})
        token = self._primary_channel_name()
        # #2826 (donjo3) — the merged snapshot keeps the last companion readings
        # as last-known-good, so provenance alone keeps this source "active" for
        # hours after the phone dropped off the add-on. Tie it to the live link.
        n = sum(1 for t in field_sources.values() if t == token)
        if n and not self._companion_adb_live():
            n = 0
        if n:
            vin_last[token] = datetime.now(tz=timezone.utc).isoformat()
        return {
            token: {
                "armed": True, "failover": False, "active": n > 0,
                "active_values": n, "total_values": len(field_sources),
                "last_active": vin_last.get(token),
            }
        }

    def _reconcile_connectivity_entities(self) -> None:
        """Prune stale per-source connectivity binary_sensors from the registry.

        The connectivity sensors are created dynamically, one per armed read channel
        (unique_id ``{vin}_connectivity_{token}`` — see ``VagSourceConnectivity
        Sensor``). When an account's channel set changes across versions or a
        reconfigure — e.g. an EU-Data-Act *token*-path primary whose channel label
        differs from an earlier build's ``eu_data_act`` — the old sensor is never
        re-created and lingers in the registry forever as a permanent
        ``unknown``/``unavailable`` leftover the user has to delete by hand (#1340,
        cyrano330). This removes any ``{vin}_connectivity_{token}`` entity whose
        ``token`` is not in the vehicle's CURRENT ``channel_status`` (the exact keys
        the sensors are built from). Conservative + fail-soft: a VIN with no
        channel_status yet (its poll hasn't produced one) is skipped, so a sensor
        whose validity we cannot determine is never removed. Scoped to THIS config
        entry, so it can never touch another integration or a second VAG entry.
        """
        try:
            from homeassistant.helpers import (  # noqa: PLC0415
                entity_registry as er,
            )

            registry = er.async_get(self.hass)
            entries = er.async_entries_for_config_entry(
                registry, self.entry.entry_id
            )
            for vin, vdata in list((self.vehicles or {}).items()):
                cs = (
                    vdata.get("channel_status") if isinstance(vdata, dict) else None
                )
                if not isinstance(cs, dict) or not cs:
                    continue  # valid set unknown for this VIN → prune nothing
                valid = {f"connectivity_{token}" for token in cs}
                from .const import vehicle_unique_id  # noqa: PLC0415

                base = vehicle_unique_id(vin, "")
                prefix = f"{base}connectivity_"
                for entry in entries:
                    uid = entry.unique_id or ""
                    if not uid.startswith(prefix):
                        continue
                    key = uid[len(base):]  # "{vin}_" → "connectivity_{token}"
                    if key in valid:
                        continue
                    _LOGGER.info(
                        "MyCupra Connect: removing orphaned connectivity entity "
                        "%s (that read channel is no longer armed for this "
                        "account)", entry.entity_id,
                    )
                    try:
                        registry.async_remove(entry.entity_id)
                    except Exception:  # noqa: BLE001 — keep pruning the rest
                        pass
        except Exception:  # noqa: BLE001 — housekeeping must never break the poll
            return

    def _self_update_entry(
        self, *, data: Any | None = None, options: Any | None = None
    ) -> None:
        """See the module-level ``_self_update_entry``."""
        _self_update_entry(self, data=data, options=options)

    def _seed_companion_placeholders(self, vins: list[str]) -> None:
        """#968 companion startup — give every companion VIN a vehicle dict by
        the time setup returns, without reading the phone.

        A restored last-known-good snapshot is left untouched. On a first-ever
        setup (no cache) a bare placeholder carrying only the VIN is seeded so
        setup does not raise NotReady; data-gated entities simply spawn on the
        first poll. ``vehicle_success`` is deliberately not set: nothing was read.
        """
        with self._vehicles_lock:
            for vin in vins:
                if not self.vehicles.get(vin):
                    self.vehicles[vin] = {
                        "vin": vin,
                        "_client": self._cariad_client,
                        "_poll_failed": False,
                    }

    async def _poll_loop(self, first_immediate: bool = False) -> None:
        """Background polling loop — runs independently of HA scheduler.

        Re-reads scan_interval from entry.options on every iteration so that
        Options-Flow changes take effect without a full integration reload.

        Nightly reduction (22:00–05:00): doubles the polling interval to reduce
        API calls and avoid rate limits during low-activity hours.

        #968 companion startup — ``first_immediate`` skips the sleep before the
        first iteration only (companion entries, whose setup read is deferred).
        """
        self._bind_companion_poll_to_entry()
        while self._started:
            # Re-read interval every iteration — picks up Options-Flow changes live
            interval_s = max(
                int(
                    self.entry.options.get(CONF_SCAN_INTERVAL)
                    or self.entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ) * 60,
                _CC_MIN_INTERVAL_S,
            )
            # Nightly reduction: double interval between 22:00 and 05:00 to cut
            # overnight cloud API calls. The local ADB companion channel has no
            # cloud quota, so the doubling only earns its keep there when its
            # wake/sleep opt-in is on (a slower night cadence then also halves
            # overnight phone-screen wakes). With a dedicated always-awake
            # companion phone it just stales the local data, so skip it (#1552).
            hour = datetime.now().hour
            nightly = hour >= 22 or hour < 5
            if nightly and not self._companion_skips_nightly_reduction():
                interval_s = interval_s * 2
                _LOGGER.debug("Nightly reduction active — interval doubled to %ds", interval_s)
            # #968 companion startup — setup skipped the inline read, so the
            # first tick reads now instead of an interval after the restart.
            if first_immediate:
                first_immediate = False
            else:
                await asyncio.sleep(float(interval_s))
            if not self._started:
                break
            try:
                # Lazy-initialise per-VIN tracking so tests bypassing __init__ work.
                if not hasattr(self, "vehicle_success"):
                    self.vehicle_success = {}
                # #1434 — this background loop is the actual periodic
                # driver (update_interval is None; _async_update_data is not the
                # periodic path here), so it needs its own _active_vins() filter.
                # Without it, a vehicle the user disabled in HA keeps being polled
                # forever by this loop even though _async_update_data() already
                # skips it correctly.
                vins = self._active_vins(list(self.vehicles.keys()))
                # #968 — refresh the ADB Bridge add-on's /health phases on the
                # same cadence, before the read. The add-on answers /health even
                # with no phone connected, so the "Companion add-on status" sensor
                # shows the pairing phase while a not-yet-paired car's read fails.
                # No-op for every entry that does not reach the phone through the
                # add-on, and it never raises.
                await self._refresh_companion_addon_status()
                # #584 — capture the client up front. A Reconfigure unload nulls
                # self._cariad_client, and any await above (sleep / watchdog /
                # capability refresh) yields long enough for that to land mid-cycle;
                # the gather below would then raise "'NoneType' object has no
                # attribute 'get_status'". _async_update_data already guards this
                # way; the background poll loop needs the same. Skip this cycle
                # cleanly if the client is gone — the next cycle re-reads it, or the
                # loop exits on _started=False.
                _client = self._cariad_client
                if _client is None:
                    continue
                results = await asyncio.gather(
                    *[_client.get_status(vin) for vin in vins],
                    return_exceptions=True,
                )
                fresh: dict[str, Any] = {}
                any_success = False
                # Lazy-initialise v1.8.7 tracking dicts so tests that bypass
                # __init__ (and pre-1.8.7 instances reloaded after upgrade)
                # still work.
                if not hasattr(self, "vehicle_failure_count"):
                    self.vehicle_failure_count = {}
                if not hasattr(self, "vehicle_last_good_at"):
                    self.vehicle_last_good_at = {}
                for vin, result in zip(vins, results):
                    if isinstance(result, Exception):
                        _LOGGER.debug("Poll failed for %s: %s", mask_vin(vin), type(result).__name__)
                        old = self.vehicles.get(vin, {})
                        old["_poll_failed"] = True
                        fresh[vin] = old
                        self.vehicle_success[vin] = False
                        self.vehicle_failure_count[vin] = (
                            self.vehicle_failure_count.get(vin, 0) + 1
                        )
                        # v1.9.0 — Error Reporter capture. Per-VIN poll failure
                        # gets logged in the ring buffer with masked context so
                        # users can 1-click report it. Wrapped in try/except —
                        # error reporting must NEVER raise.
                        # A self-healing error is not reported (#814, #2649); see
                        # _is_selfhealing_poll_error.
                        if not _is_selfhealing_poll_error(result):
                            try:
                                record_error(
                                    self.error_buffer,
                                    exception=result,
                                    brand=self.entry.data.get(CONF_BRAND, ""),
                                    vin=vin,
                                    model=self.vehicles.get(vin, {}).get("model"),
                                    endpoint="get_status",
                                )
                            except Exception:  # noqa: BLE001
                                pass
                    elif isinstance(result, VehicleData):
                        # v2.15.0a10 (#481-residue) — a no-data poll (e.g. EU
                        # Data Act portal timeout/outage) returns a bare
                        # VehicleData carrying only the VIN. If we already hold
                        # good data for this car, keep it VISIBLE ("old but
                        # visible") and count this as a failed poll so the
                        # stale-cache watchdog engages — instead of overwriting
                        # SoC/odometer with blanks and resetting the failure
                        # counter + last-good timestamp. A VIN we've never seen
                        # falls through so a brand-new car still appears.
                        if getattr(result, "no_data", False) and self.vehicles.get(vin):
                            old = self.vehicles.get(vin, {})
                            old["_poll_failed"] = True
                            fresh[vin] = old
                            self.vehicle_success[vin] = False
                            self.vehicle_failure_count[vin] = (
                                self.vehicle_failure_count.get(vin, 0) + 1
                            )
                            continue
                        annotate_provenance(self._primary_channel_name(), result)
                        # v1.10.1 (#58 Phase 2) — wrap to_dict + _enrich
                        # in their own try/except. A single VehicleData
                        # field with an unexpected type used to crash
                        # the whole vehicle's poll mid-update; now the
                        # vehicle stays available with its previous data
                        # and the failure goes to the Error Reporter.
                        try:
                            data = result.to_dict()
                            data["_client"] = self._cariad_client
                            data["_poll_failed"] = False
                            enriched = await self._enrich(data)
                        except Exception as parse_err:  # noqa: BLE001
                            _LOGGER.warning(
                                "MyCupra Connect: post-parse failure for %s — "
                                "keeping previous data: %s",
                                mask_vin(vin), type(parse_err).__name__,
                            )
                            old = self.vehicles.get(vin, {})
                            old["_poll_failed"] = True
                            fresh[vin] = old
                            self.vehicle_success[vin] = False
                            self.vehicle_failure_count[vin] = (
                                self.vehicle_failure_count.get(vin, 0) + 1
                            )
                            try:
                                record_error(
                                    self.error_buffer,
                                    exception=parse_err,
                                    brand=self.entry.data.get(CONF_BRAND, ""),
                                    vin=vin,
                                    model=self.vehicles.get(vin, {}).get("model"),
                                    endpoint="parse",
                                )
                            except Exception:  # noqa: BLE001
                                pass
                            continue
                        # b13 — Portal-safety: reconcile the fresh poll over
                        # the last-known-good snapshot — carry cumulative
                        # telemetry (SoC/odometer/range/…) forward when this
                        # poll omitted it, and reject a backwards odometer —
                        # so a partial portal payload never blanks a field and
                        # a glitched "km" reading never jumps down.
                        from .cariad.vehicle_cache import reconcile  # noqa: PLC0415
                        enriched, _discrepancies = reconcile(
                            self.vehicles.get(vin), enriched
                        )
                        if _discrepancies:
                            _LOGGER.debug(
                                "MyCupra Connect portal-safety %s: %s",
                                mask_vin(vin), "; ".join(_discrepancies),
                            )
                        # Per-source connectivity map for the connectivity
                        # binary_sensors (which sources this car is connected to,
                        # active vs standby, how many readings each provides). Fail-
                        # soft — a compute hiccup must never sink the poll.
                        try:
                            enriched["channel_status"] = self._compute_channel_status(
                                vin, enriched
                            )
                        except Exception as exc:  # noqa: BLE001
                            _LOGGER.debug(
                                "channel-status compute skipped (%s)",
                                type(exc).__name__,
                            )
                        fresh[vin] = self._apply_optimistic_hold(vin, enriched)
                        any_success = True
                        self.vehicle_success[vin] = True
                        self.vehicle_failure_count[vin] = 0
                        self.vehicle_last_good_at[vin] = datetime.now(tz=timezone.utc)
                    else:
                        fresh[vin] = self.vehicles.get(vin, {})
                        self.vehicle_success[vin] = False
                        self.vehicle_failure_count[vin] = (
                            self.vehicle_failure_count.get(vin, 0) + 1
                        )
                with self._vehicles_lock:
                    self.vehicles.update(fresh)
                # b13 — Portal-safety: persist the merged snapshot (debounced)
                # so the recorded values survive a HA restart. Best-effort.
                try:
                    self._save_vehicle_cache()
                except Exception:  # noqa: BLE001
                    pass
                # #1340 — one-time registry cleanup: now that the first poll has
                # settled channel_status (all channels armed, incl. the in-poll
                # Škoda-official arm), prune connectivity sensors for channels this
                # account no longer arms (cyrano330's orphaned connectivity_eu_data_
                # act). Runs once per session; fail-soft, never blocks the poll.
                if not getattr(self, "_connectivity_reconciled", False):
                    self._connectivity_reconciled = True
                    self._reconcile_connectivity_entities()
                # v2.26.0 (ckomma #21) — persist the companion rate-limit backoff
                # if it moved this poll. No-op for non-companion entries.
                self._persist_companion_rate_limit()
                # v1.9.0 — Refresh the two reporter repair issues. Cheap to
                # call: ``ensure_*_issue`` deletes when empty and updates
                # in-place when the IDs already exist.
                self._refresh_reporter_issues()
                await self._async_push_update(fresh, success=any_success)
            except Exception as err:  # noqa: BLE001
                is_transient_upstream = _is_selfhealing_poll_error(err)
                if is_transient_upstream:
                    # class only — the message can carry the phone's address.
                    _LOGGER.warning(
                        "MyCupra Connect: phone temporarily unavailable — %s",
                        type(err).__name__,
                    )
                else:
                    # class + status only — raw err str() can carry a VIN-path URL.
                    _LOGGER.error(
                        "MyCupra Connect poll error: %s (status=%s)",
                        type(err).__name__, getattr(err, "status", None),
                    )
                    # v1.9.0 — Error Reporter: outer poll-loop crash gets a
                    # buffer entry too. Critical because these are the kind of
                    # errors users hit and never know about (silent except).
                    try:
                        record_error(
                            self.error_buffer,
                            exception=err,
                            brand=self.entry.data.get(CONF_BRAND, ""),
                            endpoint="poll_loop",
                        )
                        self._refresh_reporter_issues()
                    except Exception:  # noqa: BLE001
                        pass
                if not hasattr(self, "vehicle_success"):
                    self.vehicle_success = {}
                if not hasattr(self, "vehicle_failure_count"):
                    self.vehicle_failure_count = {}
                # Mark all known VINs as failed — avoids stale-as-fresh.
                # ``is_vehicle_available`` still tolerates this for up to
                # ``_FAILURE_TOLERANCE`` consecutive failures and within
                # ``_STALE_CACHE_WINDOW`` so single-poll backend hiccups
                # don't ripple through every entity (we_connect_id #215).
                for vin in list(self.vehicles.keys()):
                    self.vehicle_success[vin] = False
                    self.vehicle_failure_count[vin] = (
                        self.vehicle_failure_count.get(vin, 0) + 1
                    )
                await self._async_push_update({}, success=False)

    async def async_shutdown(self) -> None:
        """Stop polling loop and release resources."""
        self._started = False
        self._shutting_down = True
        # v3.0.0a1 — the companion (ADB) client holds a TCP/ADB socket and a
        # worker thread that must be released on unload/reload, or a reconfigure
        # orphans the connection and (since ADB allows one authed session) can
        # block the freshly-built client from reconnecting until the phone times
        # out. Network clients have no ``close`` and are skipped.
        close = getattr(self._cariad_client, "close", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001
                pass
        # v4.4.0 (#968) — drop this entry's agent relay broker, so a reload does
        # not leave a stale one holding the token (two brokers on one token
        # resolve to neither, and the phone would stop binding).
        try:
            from .companion.relay import unregister_relay  # noqa: PLC0415

            unregister_relay(self.hass, self.entry.entry_id)
        except Exception:  # noqa: BLE001 - shutdown must not raise
            pass
        self._cariad_client = None
        _LOGGER.debug("MyCupra Connect: shutdown complete")

    # ── Vehicle Data Scout + Error Reporter (v1.9.0) ───────────────────────

    def _integration_version(self) -> str:
        """The manifest version for the two reports, or "" — never raises.

        #1736/#1738 — a Scout or error report is read by us days later, on a
        build we cannot see, so the report has to name it. The lookup (and the
        reason it must not be the awaitable one) lives in ``_version`` now that
        the Porsche login report needs the same line.
        """
        from ._version import integration_version  # noqa: PLC0415

        return integration_version(self.hass)

    def _refresh_reporter_issues(self) -> None:
        """Recreate / delete the two HA repair issues from current buffers.

        Called after every poll cycle. The pipeline functions handle the
        empty case (delete the issue) and the populated case (create or
        refresh in-place — registry de-dupes by issue_id).

        Wrapped here so a registry hiccup can't take down the poll loop.
        """
        brand = self.entry.data.get(CONF_BRAND, "")
        entry_id = getattr(self.entry, "entry_id", "") or ""
        version = self._integration_version()

        # Vehicle model name (e.g. "ID.4") makes the GitHub issue recognizable
        # at a glance and doubles as the maintainer's private per-model stat.
        # This goes into a PUBLIC issue title, so it must stay a *generic*
        # designation. The owner-set nickname is person-typed and is kept out of
        # the model slot upstream.
        # VIN stays masked. Entries are typically one car; pick the
        # first vehicle that carries a model name.
        model: str | None = None
        for vdata in getattr(self, "vehicles", {}).values():
            if isinstance(vdata, dict):
                m = vdata.get("model")
                if m:
                    model = m
                    break

        try:
            buffer = getattr(self, "error_buffer", None)
            records = list(buffer.records) if buffer is not None else []
            ensure_error_reporter_issue(
                self.hass,
                entry_id=entry_id,
                records=records,
                brand=brand,
                model=model,
                integration_version=version,
            )
        except Exception:  # noqa: BLE001
            pass

    def reporter_error_count(self) -> int:
        """Return the number of records in the error reporter ring buffer."""
        buffer = getattr(self, "error_buffer", None)
        return len(buffer) if buffer is not None else 0

    @property
    def is_active(self) -> bool:
        """Return True if the CARIAD polling loop is active."""
        return self._started

    def is_vehicle_available(self, vin: str) -> bool:
        """Return True if *vin* should be reported available to entities.

        Two-stage tolerance (v1.8.7):

        1. Up to ``_FAILURE_TOLERANCE`` consecutive failed polls do not
           flip the vehicle to unavailable. Single-poll backend hiccups
           are common on the CARIAD BFF and would otherwise break
           automations watching binary sensors (we_connect_id #215).
        2. Even past the tolerance threshold, if we still have a recent
           successful poll within ``_STALE_CACHE_WINDOW``, keep the
           vehicle visible. The cached state is shown with its
           ``last_updated_at`` so the user can tell it is stale; this
           matches the UX preference documented in myskoda #731.

        Defaults to True for unknown VINs (covers initial setup).
        """
        failures: dict[str, int] = getattr(self, "vehicle_failure_count", {}) or {}
        count = failures.get(vin, 0)
        if count < _FAILURE_TOLERANCE:
            return True
        last_good_map: dict[str, datetime] = (
            getattr(self, "vehicle_last_good_at", {}) or {}
        )
        last_good = last_good_map.get(vin)
        if last_good is not None:
            age = datetime.now(tz=timezone.utc) - last_good
            if age < _STALE_CACHE_WINDOW:
                return True
        # Truly unavailable — past tolerance and stale-cache window.
        return False

    def _lookup_own_device(
        self, registry: dr.DeviceRegistry, vin: str
    ) -> dr.DeviceEntry | None:
        """Look up our own vehicle device by VIN, entry-scoped.

        b13 — ``device_registry.async_get_device(identifiers=...)`` is deprecated
        (HA 2026.9, breaks 2027.8) because identifiers are no longer unique across
        config entries. ``async_get_device_by_identifier((domain, vin), entry_id)``
        (HA 2026.8+) scopes to THIS entry — strictly correct for our own device.
        getattr-guarded so pre-2026.8 cores fall back to the old method.
        """
        getter = getattr(registry, "async_get_device_by_identifier", None)
        if getter is not None:
            found: dr.DeviceEntry | None = getter((DOMAIN, vin), self.entry.entry_id)
            return found
        return registry.async_get_device(identifiers={(DOMAIN, vin)})

    def _stale_threshold_s(self) -> int:
        """How long a value may be carried before ``carried_stale`` says so.

        The option ``stale_threshold_hours`` (default 24, 1 to 168); eight scan
        intervals apply on top of it.
        """
        raw = self.entry.options.get(CONF_STALE_THRESHOLD_HOURS)
        if raw is None:
            raw = self.entry.data.get(CONF_STALE_THRESHOLD_HOURS)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raw = DEFAULT_STALE_THRESHOLD_HOURS
        hours = min(
            max(int(raw), MIN_STALE_THRESHOLD_HOURS), MAX_STALE_THRESHOLD_HOURS
        )
        interval_s = max(
            int(
                self.entry.options.get(CONF_SCAN_INTERVAL)
                or self.entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            )
            * 60,
            _CC_MIN_INTERVAL_S,
        )
        return max(hours * 3600, 8 * interval_s)

    def _active_vins(self, vins: list[str]) -> list[str]:
        """Drop VINs whose HA device *the user* disabled, so a deactivated
        vehicle stops being polled and stops consuming the daily request budget.

        Reported by Marco Schmidt via the Home Assistant Tipps und Tricks
        Facebook group: he disabled his second car but it kept updating, because
        disabling a device removes its entities without stopping the coordinator
        from polling the VIN. A vehicle with no device yet (first run) is always
        polled; polling resumes automatically when the device is re-enabled.

        Only a *user*-disabled device is skipped (``DeviceEntryDisabler.USER``).
        A device HA disabled for its OWN reasons (``CONFIG_ENTRY`` / ``INTEGRATION``
        — e.g. a transient registry state during a reload) must keep polling, or
        a car could silently fall out of rotation without the owner ever touching
        it and never come back short of clearing the state by hand (#1234 — one
        VIN on a multi-car account going quiet while its sibling kept updating).
        """
        try:
            registry = dr.async_get(self.hass)
        except Exception:  # noqa: BLE001
            return vins
        active = [
            vin
            for vin in vins
            if (dev := self._lookup_own_device(registry, vin)) is None
            or dev.disabled_by != dr.DeviceEntryDisabler.USER
        ]
        if len(active) != len(vins):
            _LOGGER.debug(
                "Skipping %d disabled vehicle(s) this poll", len(vins) - len(active)
            )
        return active

    def _seed_last_good_from_snapshot(
        self, saved_at_raw: Any, vins: list[str]
    ) -> None:
        """Seed ``vehicle_last_good_at`` for restored VINs from the snapshot's
        own save time. Without it a restored vehicle carries no last-known-good
        timestamp, so the first failed poll after a restart drops every entity
        to unavailable even though a valid cached snapshot is loaded
        (``entity_base`` availability requires ``last_good``). ``setdefault`` so
        a live value already present this session is never overwritten; a
        missing or malformed ``saved_at`` is a no-op."""
        if not hasattr(self, "vehicle_last_good_at") or self.vehicle_last_good_at is None:
            self.vehicle_last_good_at = {}
        if not isinstance(saved_at_raw, str):
            return
        try:
            dt = datetime.fromisoformat(saved_at_raw)
        except ValueError:
            return
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        for vin in vins:
            self.vehicle_last_good_at.setdefault(vin, dt)

    # ── Capabilities & feature-state plumbing (Session 2A foundation) ──────

    def command_method_available(self, command_id: str) -> bool:
        """v3.0.0a1 — does the active client implement this command?

        The dispatcher calls ``getattr(self._cariad_client, command_id)``, so a
        command whose method is absent could only ever raise AttributeError on
        press. Command entities are only created when this returns True. The
        companion client implements only the controls its preset confirms.
        A missing/None client returns True so setup-time entity creation before
        the client is built is unaffected.
        """
        client = getattr(self, "_cariad_client", None)
        if client is None:
            return True
        supports = getattr(client, "supports_command", None)
        if callable(supports):
            return bool(supports(command_id))
        return hasattr(client, command_id)

    def async_set_updated_data(self, data: Any) -> None:
        """Fold every enum value onto its options before HA sees the data.

        #2030 — the one place every push passes, so no producer has to remember it.

        ``normalize_enum_states`` mutates in place, and the pushes pass a
        *shallow* copy of ``self.vehicles``, so the stored snapshot is cleaned
        too rather than only the copy on its way out — which is what stops the
        raw token from being written back to disk and restored later. Folding an
        already-folded value is a no-op, so the paths that normalise earlier are
        unaffected.
        """
        if isinstance(data, dict):
            for vehicle in data.values():
                if isinstance(vehicle, dict):
                    normalize_enum_states(vehicle)
        super().async_set_updated_data(data)

    async def _async_push_update(self, data: dict, success: bool = True) -> None:
        """Push vehicle data to HA.

        Implements log_when_unavailable: logs once when going offline,
        once when coming back online — never fills logs with repeated errors.
        """
        if getattr(self, "_shutting_down", False):
            # A poll the unload let finish: HA removes this entry's listeners
            # only after the unload, so a push here would spawn entities on the
            # cleared platform, tied to this dead coordinator (stuck values, and
            # the reloaded entry's twins rejected as duplicate unique ids). The
            # read is already in the vehicle cache the reloaded entry restores.
            return
        if success:
            if not self._was_available:
                _LOGGER.info("MyCupra Connect: vehicle reachable again")
                self._was_available = True

            # b14 (experimental) — feed the state-transition detector ONLY here,
            # on a real data push. The 5 optimistic-echo async_set_updated_data(
            # dict(self.vehicles)) calls must NOT feed it (they'd fire phantom
            # transitions on a command echo). No-op unless a trigger subscribed.
            # getattr-guarded: the hook is purely additive, so a coordinator built
            # without __init__ (test __new__ path) simply skips it.
            _detector = getattr(self, "_transition_detector", None)
            if _detector is not None:
                _detector.feed(data)

            self.async_set_updated_data(data)
            _LOGGER.debug("MyCupra Connect: pushed %d vehicle(s) to HA", len(data))
        else:
            if self._was_available:
                _LOGGER.warning(
                    "MyCupra Connect: vehicle unreachable — entities set to unavailable"
                )
                self._was_available = False
            self.last_update_success = False
            self.async_update_listeners()

    def _prune_absent_vehicles(self, account_vins: set[str], brand: str) -> None:
        """#1628 — drop cached vehicles no longer on the account.

        ``account_vins`` MUST come from a genuine, non-empty account enumeration
        (never a partial/fallback list), so this never removes a real car. Pruning
        stops the deleted car from being polled (the poll loop drives off
        ``self.vehicles``); the pruned VIN then leaves the pushed data.
        Per-VIN sidecar state is dropped too so nothing dangles.
        """
        gone = [
            v for v in list(self.vehicles)
            if not str(v).startswith("_") and str(v) not in account_vins
        ]
        if not gone:
            return
        with self._vehicles_lock:
            for v in gone:
                self.vehicles.pop(v, None)
                self.vehicle_failure_count.pop(v, None)
                self.vehicle_last_good_at.pop(v, None)
                self._optimistic_hold.pop(v, None)
        _LOGGER.info(
            "MyCupra Connect: %d vehicle(s) no longer on the account pruned "
            "from the cache for %s", len(gone), brand,
        )

    async def _enrich(self, data: dict) -> dict:
        """Universal post-processing after every get_status() call.

        Sets fields that every brand should have but individual clients may omit:
        - last_updated_at: always UTC now
        """

        # Always stamp when we fetched
        data["last_updated_at"] = datetime.now(tz=timezone.utc)

        # #1055 (@ChristophCaina) — normalize the plug-connection text state so the
        # enum sensor can localize it. Brands emit different casings (Škoda
        # CONNECTED, VW/SEAT connected) and VW/CARIAD occasionally sends an
        # 'invalid'/'unsupported' sentinel. Lowercase it and keep only the two
        # real values; anything else → None (unavailable) rather than an
        # untranslatable raw string. plug_connected (the boolean) is unaffected.
        normalize_enum_states(data)

        # The phone reports only whether the cable is in. Derived in the positive
        # direction only: "not connected" can also mean that nothing was read.
        if data.get("plug_state") is None and data.get("plug_connected") is True:
            data["plug_state"] = "connected"
            _fs = data.get("field_sources")
            if isinstance(_fs, dict):
                _fs["plug_state"] = "derived:plug_connected"

        # v2.22.0 (evcc) — normalized IEC-61851 charge status for the evcc
        # connector (see docs/EVCC.md). Only set for cars that report charging
        # data (EVs); combustion cars leave it unset so no phantom sensor spawns.
        _evcc = evcc_charge_status(data)
        if _evcc is not None:
            data["evcc_charge_status"] = _evcc

        # Fix #32: Defensive is_charging reset.
        # When plug is disconnected, charging MUST be False regardless of API state.
        # Prevents is_charging staying stuck on "True" after charging ends.
        # On a companion entry only a KNOWN disconnect counts: the app screens
        # never show the plug, so it stays None there, and a None used to force
        # a live charging session to "not charging". Cloud channels keep the
        # original rule, so a poll without the plug block still clears a stuck
        # is_charging.
        _plug = data.get("plug_connected")
        _unplugged = _plug is False
        if _unplugged and data.get("is_charging"):
            data["is_charging"] = False
            _LOGGER.debug(
                "is_charging reset to False — plug not connected (defensive fix #32)"
            )

        return data

    def _seed_companion_synced_at(self, vins: list[str]) -> None:
        """#968 — start the companion's car sync time from the snapshot.

        The time only moves forward within a run, so starting from the
        restored value keeps a restart or reload from putting it back.
        """
        restore = getattr(self._cariad_client, "restore_synced_at", None)
        if restore is None:
            return
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        for vin in vins:
            raw = self.vehicles.get(vin, {}).get("companion_app_synced_at")
            seen = raw if isinstance(raw, datetime) else (
                dt_util.parse_datetime(raw) if isinstance(raw, str) else None
            )
            if seen is not None:
                restore(seen)

    def _save_vehicle_cache(self) -> None:
        """Persist the last-known-good vehicle snapshot (debounced 30s).

        Portal-safety: strips runtime-only keys and writes the recorded values
        to ``.storage`` so they survive a Home Assistant restart. Scheduled via
        ``async_delay_save`` so it never blocks the poll.
        """
        store = getattr(self, "_vehicle_store", None)
        if store is None:
            return

        def _snapshot() -> dict[str, Any]:
            from .cariad.vehicle_cache import (  # noqa: PLC0415
                account_identity_hash,
                strip_runtime,
            )
            from .const import CONF_VIN  # noqa: PLC0415
            with self._vehicles_lock:
                vehicles = {
                    vin: strip_runtime(v)
                    for vin, v in self.vehicles.items()
                    if vin != "_meta" and isinstance(v, dict)
                }
            return {
                "saved_at": datetime.now(tz=timezone.utc).isoformat(),
                "vehicles": vehicles,
                # #1878 — fingerprint of the account this snapshot belongs to, so
                # a reauth onto a DIFFERENT account (same entry id) discards it
                # rather than resurrecting the old account's SoC / position.
                "identity_hash": account_identity_hash(
                    self.entry.data.get(CONF_VIN)
                ),
            }

        store.async_delay_save(_snapshot, 30)

    async def _async_update_data(self) -> dict[str, Any]:
        """Manual refresh — fetches fresh status for all known VINs."""
        if not self._started or self._cariad_client is None:
            with self._vehicles_lock:
                return dict(self.vehicles)
        # #584 (2026-07-22, Mattheisen87) — capture the client into a local up
        # front. A Reconfigure runs an unload that sets ``self._cariad_client =
        # None`` mid-flight; without the local, the ``await`` below yields, the
        # attribute is nulled, and the next ``self._cariad_client.get_status``
        # raises ``'NoneType' object has no attribute 'get_status'`` (reported
        # right after Reconfigure). The captured object stays valid (or fails
        # cleanly as a closed session, handled by the except → cached data).
        client = self._cariad_client
        try:
            # #1434 — this manual-refresh path (triggered by
            # async_request_refresh(), i.e. after every command against ANY
            # vehicle on the account) was completely unfiltered: sending a
            # command to one car re-polled every other car too, including
            # ones the user disabled in HA.
            vins = self._active_vins(list(self.vehicles.keys()))
            results = await asyncio.gather(
                *[client.get_status(vin) for vin in vins],
                return_exceptions=True,
            )
            # v2.18.0 (A1) — same shape as the setup fetch: merge + enrich
            # outside the lock, assign inside.
            #
            # This path runs on every async_request_refresh(), i.e. after every
            # command. It stored the raw primary, so locking the car made its
            # supplementary fields (vw.de odometer, portal SoC, …) blank out
            # until the next poll tick — data we already had, thrown away.
            refreshed: list[tuple[str, dict[str, Any]]] = []
            for vin, result in zip(vins, results):
                if isinstance(result, Exception):
                    _LOGGER.debug("Refresh failed for %s: %s", mask_vin(vin), type(result).__name__)
                    continue
                if isinstance(result, VehicleData):
                    # v2.29.x — portal-safety, mirroring the poll path
                    # (coordinator.py:2214/2298). This manual-refresh path runs
                    # after EVERY command (async_request_refresh), so a no-data
                    # result (empty/failed portal ZIP -> no_data=True, all
                    # telemetry None) landed here and clobbered good
                    # SoC/odometer/range with blanks — the residual third member
                    # of the #702 self.vehicles clobber family. Keep
                    # last-known-good VISIBLE when we already hold it; otherwise
                    # reconcile the fresh payload over last-good so a partial
                    # refresh never blanks a field (and a backwards odometer is
                    # rejected). A never-seen VIN still falls through.
                    if getattr(result, "no_data", False) and self.vehicles.get(vin):
                            continue
                    annotate_provenance(self._primary_channel_name(), result)
                    data = result.to_dict()
                    data["_client"] = client
                    enriched = await self._enrich(data)
                    from .cariad.vehicle_cache import reconcile  # noqa: PLC0415
                    enriched, _disc = reconcile(self.vehicles.get(vin), enriched)
                    # v4.7.10 (#465, toglo) — recompute the per-source
                    # connectivity map the SAME fail-soft way the poll loop does
                    # (see ~4160). This command-refresh path had skipped it, so
                    # after every command the connectivity binary_sensors + the
                    # Datenquelle sensor snapped to the last poll's map (or blank
                    # for a never-polled VIN) and flipped back on the next tick.
                    try:
                        enriched["channel_status"] = self._compute_channel_status(
                            vin, enriched
                        )
                    except Exception as exc:  # noqa: BLE001
                        _LOGGER.debug(
                            "channel-status compute skipped (%s)",
                            type(exc).__name__,
                        )
                    refreshed.append((vin, enriched))

            with self._vehicles_lock:
                for vin, data in refreshed:
                    self.vehicles[vin] = self._apply_optimistic_hold(vin, data)
            # v2.26.0 (ckomma #21) — persist a companion rate-limit backoff if a
            # write during this manual refresh tripped it. No-op otherwise.
            self._persist_companion_rate_limit()
            _LOGGER.debug("MyCupra Connect: Manual refresh OK")
            return dict(self.vehicles)
        except Exception as err:  # noqa: BLE001
            # class + status only — raw err str() can carry a VIN-path URL.
            _LOGGER.error(
                "MyCupra Connect: Manual refresh failed: %s (status=%s)",
                type(err).__name__, getattr(err, "status", None),
            )
            with self._vehicles_lock:
                return dict(self.vehicles)

    async def async_companion_doors(
        self, vin: str, *, lock: bool, code: str | None = None,
        confirmed: Callable[[], None] | None = None,
    ) -> None:
        """Lock or unlock through the companion app with the typed ``code``.

        The S-PIN is typed into the app each time and is never read from the stored
        config (#968): the API path's stored S-PIN must not be typed into the UI unasked.
        The new state is shown once the app shows it, never before: a car shown as locked
        while it is open is worse than a slow answer. ``confirmed`` runs at that moment.
        """
        spin = code
        if not spin:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="spin_required",
            )

        def shown() -> None:
            if confirmed is not None:
                confirmed()
            self._optimistic_set(vin, {"doors_locked": lock})

        await self._cariad_cmd(
            vin, "command_lock" if lock else "command_unlock", spin=spin, confirmed=shown,
        )

    async def async_lock(self, vin: str) -> None:
        await self.async_companion_doors(vin, lock=True)

    async def async_unlock(self, vin: str) -> None:
        await self.async_companion_doors(vin, lock=False)

    async def async_start_climatisation(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI: climate flips to active
        # immediately. Backend value will overwrite on next poll if it
        # disagrees (which is rare — start succeeds for entitled VINs).
        await self._cariad_cmd_optimistic(
            vin, "command_start_climate",
            optimistic={
                "climatisation_state": "VENTILATION",
                "climatisation_active": True,
            },
        )

    async def async_stop_climatisation(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI.
        await self._cariad_cmd_optimistic(
            vin, "command_stop_climate",
            optimistic={
                "climatisation_state": "OFF",
                "climatisation_active": False,
            },
        )

    async def async_start_climate_control(
        self,
        vin: str,
        *,
        temp_c: float | None = None,
    ) -> None:
        """Start the climate control, optionally with a new temperature."""
        await self._cariad_cmd_optimistic(
            vin, "command_start_climate_control",
            optimistic={
                "climatisation_state": "VENTILATION",
                "climatisation_active": True,
            },
            temp_c=temp_c,
        )

    async def async_start_charging(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI. Backend usually
        # transitions through READY_FOR_CHARGING → CHARGING within
        # 5–15 s; we set the final value optimistically.
        await self._cariad_cmd_optimistic(
            vin, "command_start_charging",
            optimistic={"charging_state": "CHARGING", "is_charging": True},
        )

    async def async_stop_charging(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI.
        await self._cariad_cmd_optimistic(
            vin, "command_stop_charging",
            optimistic={"charging_state": "NOT_CHARGING", "is_charging": False},
        )

    async def async_set_target_soc(self, vin: str, target: int) -> None:
        await self._cariad_cmd(vin, "command_set_target_soc", target=target)

    async def async_set_battery_care(self, vin: str, enabled: bool) -> None:
        """Switch the battery care mode of the HV battery."""
        await self._cariad_cmd_optimistic(
            vin, "command_set_battery_care",
            optimistic={"battery_care_enabled": enabled},
            enabled=enabled,
        )

    async def async_set_climatisation_temperature(self, vin: str, temp_c: float) -> None:
        # Companion (ADB): the app's sheet has no Save, Start applies the dial.
        # With the climate off the temperature is only stored for the next
        # Start, so it skips the command lock and the post-command refresh (a
        # refresh reads the phone). While it runs, the dial is moved now: a
        # command like any other, which costs one car request.
        store = getattr(self._cariad_client, "store_climate_target_temperature", None)
        if callable(store):
            store(temp_c)
            self.async_update_listeners()
            if not (self.data or {}).get(vin, {}).get("climatisation_active"):
                return
        await self._cariad_cmd(vin, "command_set_climate_temperature", temp_c=temp_c)

    async def async_set_departure_timer(
        self,
        vin: str,
        timer_id: int,
        enabled: bool | None,
        departure_time: str | None,
        recurring_on: list[str] | None = None,
        one_off_day: str | None = None,
    ) -> None:
        """Set a departure timer in the app.

        ``enabled`` None leaves the switch alone. ``recurring_on`` (weekdays) and
        ``one_off_day`` (a date) exclude each other.
        """
        await self._cariad_cmd(
            vin,
            "command_set_departure_timer",
            timer_id=timer_id,
            enabled=enabled,
            departure_time=departure_time,
            recurring_on=recurring_on,
            one_off_day=one_off_day,
        )

    def _ensure_dispatcher(self) -> Any:  # CommandDispatcher (avoid TYPE_CHECKING import)
        """Return ``self._dispatcher``, lazily creating one if missing.

        v1.25.0 PR-D: tests that bypass __init__ via __new__() may not
        have a dispatcher set; this fallback ensures coord-level
        delegations still work. Production __init__ sets it eagerly.
        """
        from ._command_dispatcher import CommandDispatcher  # noqa: PLC0415
        d = getattr(self, "_dispatcher", None)
        if d is None:
            d = CommandDispatcher(self)
            self._dispatcher = d
        return d

    def _get_command_lock(self, vin: str, command_class: str) -> asyncio.Lock:
        """v1.13.0 (#63 Phase 2) — per-VIN per-command-class asyncio.Lock.

        v1.25.0 PR-D: state moved to ``self._dispatcher`` (CommandDispatcher).
        See ``_command_dispatcher.py`` module docstring for refactor plan.
        """
        return self._ensure_dispatcher().get_command_lock(vin, command_class)  # type: ignore[no-any-return]

    def _persist_companion_rate_limit(self) -> None:
        """v2.26.0 (ckomma #21) — persist the companion (ADB) rate-limit backoff.

        So an account lockout survives an HA restart. No-op unless this is a
        companion entry and the value actually changed (avoids churn). The last
        command time goes with it, so a restart keeps the gap between commands.
        """
        from .const import (  # noqa: PLC0415
            CONF_COMPANION_LAST_WRITE_AT,
            CONF_COMPANION_RATE_LIMIT_UNTIL,
        )
        client = getattr(self, "_cariad_client", None)
        until = float(getattr(client, "companion_rate_limited_until", 0.0) or 0.0)
        current = float(self.entry.data.get(CONF_COMPANION_RATE_LIMIT_UNTIL) or 0.0)
        data = {**self.entry.data, CONF_COMPANION_RATE_LIMIT_UNTIL: until}
        last = getattr(client, "companion_last_write_at", 0.0)
        last = float(last) if isinstance(last, (int, float)) else 0.0
        # 0 means no command this run: keep what an earlier run stored.
        written = last and last != float(
            self.entry.data.get(CONF_COMPANION_LAST_WRITE_AT) or 0.0
        )
        if written:
            data[CONF_COMPANION_LAST_WRITE_AT] = last
        if until == current and not written:
            return
        try:
            _self_update_entry(self, data=data)
        except Exception:  # noqa: BLE001
            pass

    def set_companion_read(self, opt_in: str, enabled: bool) -> None:
        """Apply a companion nav-read switch to the running channel."""
        setter = getattr(self._cariad_client, "set_nav_opt_in", None)
        if callable(setter):
            setter(opt_in, enabled)

    async def _apply_companion_transport_flags(self) -> None:
        """Push the wake/sleep and close-app options to the live transport.

        Applied under the channel's screen lock, without rebuilding the channel,
        so the write min-interval and cooldown state are preserved.
        """
        setter = getattr(self._cariad_client, "set_transport_flags", None)
        if not callable(setter):
            return
        from .const import (  # noqa: PLC0415
            CONF_COMPANION_CLOSE_APP,
            CONF_COMPANION_WAKE_SLEEP,
        )

        await setter(
            wake_sleep=bool(self.entry.data.get(CONF_COMPANION_WAKE_SLEEP, False)),
            close_app=bool(self.entry.data.get(CONF_COMPANION_CLOSE_APP, False)),
        )

    def companion_lock_allowed(self) -> bool:
        """Whether the options allow locking through the app; read anew for every command."""
        from .const import CONF_COMPANION_ALLOW_LOCK  # noqa: PLC0415

        options = dict(getattr(self.entry, "options", None) or {})
        return bool(options.get(
            CONF_COMPANION_ALLOW_LOCK, self.entry.data.get(CONF_COMPANION_ALLOW_LOCK, False)
        ))

    def _companion_adb_live(self) -> bool:
        """#2826 (donjo3) — True when the ADB Bridge add-on currently has a phone
        connected, read from the /health phase refreshed each poll into
        ``_companion_addon_status`` by ``_refresh_companion_addon_status``. Unknown
        (not probed yet) counts as live, so the connectivity sensor is never forced
        to standby before the first health read; a reachable add-on with no phone
        (``connected`` false / waiting) or an unreachable one counts as not live."""
        st = getattr(self, "_companion_addon_status", None)
        if not isinstance(st, dict):
            return True
        return st.get("connected") is True

    def _companion_skips_nightly_reduction(self) -> bool:
        """#1552 — a companion (ADB) entry reads over local ADB, which has no
        cloud rate limit, so the overnight interval doubling only makes sense
        when its wake/sleep opt-in is on (there the slower cadence also halves
        overnight phone-screen wakes). A dedicated always-awake companion phone
        should keep its daytime cadence at night, so skip the reduction for it."""
        from .const import CONF_COMPANION_WAKE_SLEEP  # noqa: PLC0415

        # Read the toggle exactly like the companion client does (options THEN
        # data — the Options flow writes to entry.options; see _companion_opt).
        wake_sleep = bool(
            self.entry.options.get(
                CONF_COMPANION_WAKE_SLEEP,
                self.entry.data.get(CONF_COMPANION_WAKE_SLEEP, False),
            )
        )
        return not wake_sleep

    def companion_app_sync_interval_s(self) -> float:
        """#968 — the "Synchronise now" interval in seconds, 0 when off.

        Options THEN data, as for the poll interval.
        """
        from .const import (  # noqa: PLC0415
            COMPANION_APP_SYNC_OFF,
            CONF_COMPANION_APP_SYNC_INTERVAL,
            DEFAULT_COMPANION_APP_SYNC_INTERVAL,
            MAX_COMPANION_APP_SYNC_INTERVAL,
            MIN_COMPANION_APP_SYNC_INTERVAL,
        )

        raw = self.entry.options.get(CONF_COMPANION_APP_SYNC_INTERVAL)
        if raw is None:
            raw = self.entry.data.get(
                CONF_COMPANION_APP_SYNC_INTERVAL, DEFAULT_COMPANION_APP_SYNC_INTERVAL
            )
        try:
            minutes = int(raw)
        except (TypeError, ValueError):
            minutes = DEFAULT_COMPANION_APP_SYNC_INTERVAL
        if minutes <= COMPANION_APP_SYNC_OFF:
            return 0.0
        minutes = max(
            MIN_COMPANION_APP_SYNC_INTERVAL,
            min(minutes, MAX_COMPANION_APP_SYNC_INTERVAL),
        )
        return float(minutes * 60)

    async def _companion_app_sync_loop(self) -> None:
        """#968 — tap the app's "Synchronise now" every sync interval.

        Independent of ``_poll_loop``: that one re-reads the app screen, this
        one makes the car send fresh data, then polls once the app has had time
        to receive it. Wakes at least once a minute so a slider change applies
        without a reload. The interval counts from the newest of: the last
        sync attempt (the Force vehicle refresh button's included, so the two
        never wake the car minutes apart), the car's last data (a car that
        sent data on its own, say while driven, needs no tap) and the last
        command tap. The last two survive a restart, so a restart neither
        delays an overdue sync by a full interval nor wakes the car when the
        last sync is recent. With neither known, the first sync waits a full
        interval. Turning the slider from 0 back on starts a fresh interval.

        Every attempt is followed by a screen read, so the App request status
        sensor shows its outcome: after an accepted sync once the car has had
        time to answer, otherwise straight away.
        """
        import time  # noqa: PLC0415

        # A restart counts as a sync only when nothing tells when the car
        # last sent data or was last asked.
        self._companion_last_sync_mono = (
            time.monotonic() if self._companion_sync_basis_age_s() is None else None
        )
        while self._started:
            interval = self.companion_app_sync_interval_s()
            if interval <= 0:
                self._companion_last_sync_mono = time.monotonic()
                await asyncio.sleep(60.0)
                continue
            since = [
                age for age in (
                    None if self._companion_last_sync_mono is None
                    else time.monotonic() - self._companion_last_sync_mono,
                    self._companion_sync_basis_age_s(),
                ) if age is not None
            ]
            remaining = interval - min(since, default=interval)
            if remaining > 0:
                await asyncio.sleep(min(remaining, 60.0))
                continue
            # Stamp here too: a skipped attempt (Read-only Mode, no sync
            # command) returns before the sync stamps the clock, and must
            # still wait a full interval instead of spinning the event loop.
            self._companion_last_sync_mono = time.monotonic()
            outcome = await self.async_companion_sync_vehicle()
            if outcome is None:
                continue
            if outcome:
                await asyncio.sleep(_APP_SYNC_READBACK_S)
            if self._started:
                await self.async_request_refresh()

    def _companion_sync_basis_age_s(self) -> float | None:
        """#968 — seconds since the car last sent data or was last tapped.

        From what survives a restart: the car's sync time in the snapshot (kept
        current by every read) and the persisted last command time, which every
        *Synchronise now* tap sets. None when neither is known. A time in the
        future (a clock step) counts as just now.
        """
        from homeassistant.util import dt as dt_util  # noqa: PLC0415

        from .const import CONF_COMPANION_LAST_WRITE_AT  # noqa: PLC0415

        newest: float | None = None
        for vehicle in self.vehicles.values():
            raw = vehicle.get("companion_app_synced_at") if isinstance(vehicle, dict) else None
            seen = raw if isinstance(raw, datetime) else (
                dt_util.parse_datetime(raw) if isinstance(raw, str) else None
            )
            if seen is not None and seen.tzinfo is not None:
                newest = max(newest or 0.0, seen.timestamp())
        client = getattr(self, "_cariad_client", None)
        written = getattr(client, "companion_last_write_at", 0.0)
        if not isinstance(written, (int, float)) or not written:
            written = self.entry.data.get(CONF_COMPANION_LAST_WRITE_AT) or 0.0
        if isinstance(written, (int, float)) and written:
            newest = max(newest or 0.0, float(written))
        if newest is None:
            return None
        import time  # noqa: PLC0415

        return max(0.0, time.time() - newest)

    async def async_companion_sync_vehicle(self) -> bool | None:
        """#968 — one "Synchronise now".

        True when the app is syncing, False when the attempt was refused (the
        car's request limit, version gate, button not found), None when no
        attempt was made (not a companion entry, Read-only Mode). Never raises:
        the loop tries again next interval, and while the car's power budget is
        used up each try is the probe that notices it is back.
        """
        if self.is_read_only():
            return None
        client = getattr(self, "_cariad_client", None)
        sync = getattr(client, "command_sync_vehicle", None)
        supports = getattr(client, "supports_command", None)
        if sync is None or not callable(supports) or not supports("command_sync_vehicle"):
            return None
        import time  # noqa: PLC0415

        # One clock for the loop and the button: every attempt, tapped or
        # refused, restarts the sync interval.
        self._companion_last_sync_mono = time.monotonic()
        try:
            started = await sync(getattr(client, "_vin", ""))
        except Exception as err:  # noqa: BLE001 - a background sync must not die
            restricted = getattr(getattr(client, "_channel", None), "request_state", None)
            _LOGGER.log(
                logging.INFO if restricted == "restricted" else logging.WARNING,
                "MyCupra Connect: companion vehicle sync skipped: %s", err,
            )
            return False
        finally:
            self._persist_companion_rate_limit()
        _LOGGER.debug(
            "MyCupra Connect: companion vehicle sync %s",
            "requested" if started else "already running in the app",
        )
        return True

    async def async_companion_force_refresh(self) -> None:
        """#968 — Force vehicle refresh button: one "Synchronise now", then a read.

        Like one turn of ``_companion_app_sync_loop``: an accepted sync is read
        back once the car has had time to answer, in the background so the
        press returns after the tap. A refused sync is read at once, so the App
        request status sensor shows why, and the press fails with that reason.
        """
        from homeassistant.exceptions import HomeAssistantError  # noqa: PLC0415

        outcome = await self.async_companion_sync_vehicle()
        if outcome:
            self._companion_background_task(
                self._companion_sync_readback(), f"{DOMAIN}_app_sync_readback"
            )
            return
        await self.async_request_refresh()
        if outcome is False:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="companion_sync_refused",
            )

    async def _companion_sync_readback(self) -> None:
        """Re-read the app once the car has had time to answer a sync.

        The press asked for fresh data, so every detail screen is read, also
        those that otherwise wait for a trip or new car data.
        """
        await asyncio.sleep(_APP_SYNC_READBACK_S)
        if self._started:
            self.companion_walk_details_next()
            await self.async_request_refresh()

    @property
    def companion_addon_status(self) -> dict[str, Any] | None:
        """#968 — the ADB Bridge add-on's last /health phases, or None.

        Per entry (one add-on per companion entry), refreshed by
        ``_refresh_companion_addon_status`` on the poll cadence. The
        "Companion add-on status" sensor reads this. ``None`` before the first
        probe; ``{"unreachable": True}`` when the add-on could not be reached.
        Never carries an IP, serial or token — ``health`` sanitises its output.
        """
        return getattr(self, "_companion_addon_status", None)

    async def _refresh_companion_addon_status(self) -> None:
        """#968 — refresh the add-on's /health phases for the status sensor.

        Runs on the existing poll cadence (no tight loop of its own) and, unlike
        a vehicle read, needs no phone connected: a not-yet-paired add-on still
        answers /health, so the status sensor shows the pairing phase while the
        car read fails. A no-op for every entry that does not reach the phone
        through the add-on. Never raises — a poll must not die on a diagnostic
        probe — and records only the sanitised phases, never an IP/serial/token.
        """
        transport = getattr(getattr(self, "_cariad_client", None), "_transport", None)
        health = getattr(transport, "health", None)
        if not callable(health):
            return
        try:
            self._companion_addon_status = await health()
        except Exception:  # noqa: BLE001 — a status probe must never fail the poll
            # Distinct from "before first probe" (None): the add-on is down, the
            # token is wrong, or the host/port is off — the sensor says so.
            self._companion_addon_status = {"unreachable": True}

    def companion_walk_details_next(self) -> None:
        """#968 — have the next companion read walk every detail it reads.

        Driving data, the parking position and Vehicle Health are otherwise
        read only after a trip or new car data. No-op for a cloud client.
        """
        walk = getattr(self._cariad_client, "walk_details_next_read", None)
        if walk is not None:
            walk()

    def _companion_background_task(self, coro: Any, name: str) -> None:
        """Start a companion background task tied to this config entry, so HA
        cancels it on unload instead of leaving it to tap the phone under the
        reloaded entry."""
        self.entry.async_create_background_task(self.hass, coro, name)

    def _bind_companion_poll_to_entry(self) -> None:
        """Have HA cancel this companion entry's poll loop on unload.

        The loop is started from the hass-scoped setup finish, so it is tied to
        the entry from inside: the running task cancels with the entry's other
        background tasks. Other strategies keep their loop as it was.
        """
        task = asyncio.current_task()
        on_unload = getattr(self.entry, "async_on_unload", None)
        if task is None or not callable(on_unload):
            return

        def _cancel() -> None:
            task.cancel()

        on_unload(_cancel)

    async def async_reset_companion_cooldown(self) -> None:
        """v2.26.0 (ckomma #22) — user-initiated clear of a stuck companion
        failure/rate-limit backoff, then an immediate re-read.

        The channel backs off adaptively after failures and for hours after an
        app rate-limit banner. If the underlying cause is gone (phone rebooted,
        app reopened) the user should not have to wait out the backoff — this
        button clears it and polls now.
        """
        client = getattr(self, "_cariad_client", None)
        reset = getattr(client, "reset_cooldown", None)
        if callable(reset):
            reset()
            # The persisted backoff must go too, else the next restart restores
            # the lockout we just cleared.
            self._persist_companion_rate_limit()
        await self.async_request_refresh()

    def is_structural_read_only(self) -> bool:
        """True when the app screens of this brand are not verified for commands.

        Writes are refused at the channel anyway then (a wrong tap on an
        unconfirmed screen map could hit the wrong control on the car), so no
        command entity is created and the Options-Flow switch changes nothing.
        """
        from .companion.presets import PRESETS  # noqa: PLC0415

        preset = PRESETS.get(str(self.entry.data.get(CONF_BRAND, "")).lower())
        return preset is None or not preset.writable

    def is_read_only(self) -> bool:
        """v1.12.0 (#63) — return True if user enabled Read-only Mode.

        When True, command-bound entity platforms (lock, switch, button,
        climate, number) skip entity creation entirely. Sensor +
        binary_sensor + device_tracker platforms create normal status
        entities. Service calls that would send commands raise
        ServiceValidationError before reaching the API.

        Lookup order: unverified brand (structural) > options (Options Flow) >
        data (initial config) > False default.

        A brand whose app screens are not verified for commands is read-only
        regardless of the user toggle, see ``is_structural_read_only``.
        """
        if self.is_structural_read_only():
            return True
        options = dict(getattr(self.entry, "options", None) or {})
        data = dict(getattr(self.entry, "data", None) or {})
        # #543 — honour the documented precedence: an explicit Options-Flow
        # value (True OR False) wins over the initial config ``data``. The old
        # OR collapsed both to True, so disabling read-only in the Options Flow
        # was ignored whenever ``data`` had been force-set True at first setup.
        if isinstance(options, dict) and CONF_READ_ONLY in options:
            return options.get(CONF_READ_ONLY) is True
        if isinstance(data, dict) and CONF_READ_ONLY in data:
            return data.get(CONF_READ_ONLY) is True
        return False

    def _optimistic_set(self, vin: str, fields: dict[str, Any]) -> dict[str, Any]:
        """v1.11.1 (3B-Part-3 — myskoda #832 pattern) — push expected
        post-command values into ``self.vehicles[vin]`` immediately so
        the HA UI reflects the user action without waiting 10–30 s for
        the API roundtrip. Returns a snapshot of the previous values
        so the caller can revert on failure.

        Notifies HA listeners (``async_set_updated_data``) right away —
        the entity ``is_locked`` / ``hvac_mode`` / etc. flips before
        the actual command reaches the backend. Pattern lifted from
        ``skodaconnect/myskoda`` PR #832 ("Optimistic state for lock
        and air-conditioning"), where users complained that the lock
        switch felt unresponsive without it.
        """
        previous: dict[str, Any] = {}
        with self._vehicles_lock:
            current = self.vehicles.get(vin)
            if not isinstance(current, dict):
                return previous
            for key, value in fields.items():
                previous[key] = current.get(key)
                current[key] = value
        # v2.17.2 (#666) — hold these values across the next few polls so a
        # slow backend reflecting the command doesn't snap the UI back.
        import time  # noqa: PLC0415
        expiry = time.monotonic() + _OPTIMISTIC_HOLD_SECONDS
        hold_root = getattr(self, "_optimistic_hold", None)
        if hold_root is None:
            hold_root = self._optimistic_hold = {}
        holds = hold_root.setdefault(vin, {})
        for key, value in fields.items():
            holds[key] = (value, expiry)
        # Push the optimistic snapshot to HA so entities update now.
        try:
            self.async_set_updated_data(dict(self.vehicles))
        except Exception:  # noqa: BLE001
            # async_set_updated_data may be a no-op in some test contexts —
            # the data dict mutation above is what really matters.
            pass
        return previous

    def _optimistic_revert(self, vin: str, previous: dict[str, Any]) -> None:
        """Restore the snapshot returned by ``_optimistic_set`` after a
        failed command. Same notify-after-mutate pattern."""
        if not previous:
            return
        with self._vehicles_lock:
            current = self.vehicles.get(vin)
            if not isinstance(current, dict):
                return
            for key, value in previous.items():
                current[key] = value
        # Command failed → drop the hold so the backend state takes over at once.
        hold_root = getattr(self, "_optimistic_hold", None)
        if hold_root:
            holds = hold_root.get(vin)
            if holds:
                for key in previous:
                    holds.pop(key, None)
                if not holds:
                    hold_root.pop(vin, None)
        try:
            self.async_set_updated_data(dict(self.vehicles))
        except Exception:  # noqa: BLE001
            pass

    def _apply_optimistic_hold(
        self, vin: str, fresh: dict[str, Any]
    ) -> dict[str, Any]:
        """Reconcile a freshly-polled vehicle dict with any optimistic holds.

        For each held key: drop the hold once the window elapses OR the backend
        value matches the optimistic one (confirmed); otherwise keep the
        optimistic value in ``fresh`` so a command's effect doesn't snap back
        while VW's backend catches up (#666). Mutates + returns ``fresh``."""
        hold_root = getattr(self, "_optimistic_hold", None)
        if not hold_root:
            return fresh
        holds = hold_root.get(vin)
        if not holds:
            return fresh
        import time  # noqa: PLC0415
        now = time.monotonic()
        for key in list(holds):
            value, expiry = holds[key]
            if now >= expiry:
                del holds[key]                     # window elapsed → trust backend
            elif key in fresh and fresh[key] == value:
                del holds[key]                     # backend caught up → confirmed
            else:
                # No optimistic key is in CARRY_FORWARD_FIELDS, so none carries a marker.
                fresh[key] = value                 # still pending → hold optimistic
        if not holds:
            hold_root.pop(vin, None)
        return fresh

    async def _cariad_cmd_optimistic(
        self,
        vin: str,
        method: str,
        optimistic: dict[str, Any],
        **kwargs: Any,
    ) -> None:
        """Optimistic-UI variant of ``_cariad_cmd``.

        Sets the expected post-command state immediately, dispatches the
        actual API command, and reverts the UI state on failure. Used by
        actuator wrappers (``async_lock``, ``async_start_climatisation``
        etc.) where the API takes 10–30 s and the UI would otherwise feel
        unresponsive.
        """
        previous = self._optimistic_set(vin, optimistic)
        try:
            await self._cariad_cmd(vin, method, **kwargs)
        except Exception:
            self._optimistic_revert(vin, previous)
            raise

    # Map command-method-name → command-class for per-VIN-per-class lock.
    # v1.13.0 (#63 Phase 2). Same class = mutually-exclusive (e.g. you
    # can't start_climate while stop_climate is mid-flight). Different
    # class = parallel (you CAN unlock while charging command runs).
    _COMMAND_CLASS = {
        "command_lock": "lock",
        "command_unlock": "lock",
        "command_start_climate": "climate",
        "command_stop_climate": "climate",
        "command_set_climate_temperature": "climate",
        "command_start_climate_control": "climate",
        "command_start_charging": "charging",
        "command_stop_charging": "charging",
        "command_set_target_soc": "charging",
        "command_set_battery_care": "charging",
        "command_start_window_heating": "window_heating",
        "command_stop_window_heating": "window_heating",
        "command_set_departure_timer": "departure_timer",
    }

    async def _cariad_cmd(self, vin: str, method: str, **kwargs: Any) -> None:
        """Dispatch a command to the companion client then refresh state.

        v1.13.0 (#63 Phase 2) — wraps every command in a per-VIN
        per-command-class asyncio.Lock with 60s timeout. Prevents
        double-click storms from tapping through the app twice at once.
        """
        if self._cariad_client is None:
            _LOGGER.error("MyCupra Connect: no companion client — cannot execute %s", method)
            return
        # v1.13.0 (#63 Phase 2) — acquire per-VIN per-class lock.
        # Different classes (lock / climate / charging / etc.) can run
        # in parallel; same-class commands serialize. asyncio.timeout
        # (Python 3.11+) prevents deadlock if a hung command never
        # releases the lock — after 60s we proceed anyway.
        cmd_class = self._COMMAND_CLASS.get(method, method)
        lock = self._get_command_lock(vin, cmd_class)
        # b7 (grounded audit P1-1) — time only LOCK ACQUISITION, never command
        # execution. The old code wrapped the whole dispatch (which included a full
        # multi-VIN async_request_refresh) in a 60s timeout, so a slow / multi-VIN /
        # portal account blew the budget and then RE-DISPATCHED the physical command
        # UNLOCKED → a non-idempotent charge/unlock/aux-heat was sent to the car
        # TWICE. No competitor re-issues on timeout. On a contended lock we now
        # surface a soft "busy" error and never re-send; the refresh moved out of
        # the locked/timed section entirely (see below).
        try:
            await asyncio.wait_for(lock.acquire(), _COMMAND_LOCK_TIMEOUT)
        except TimeoutError:
            _LOGGER.warning(
                "MyCupra Connect: %s(%s) skipped — another same-class command is "
                "still running after %ss",
                method, mask_vin(vin), _COMMAND_LOCK_TIMEOUT,
            )
            raise HomeAssistantError(
                f"{method} skipped: another command for this vehicle is still "
                "in progress"
            ) from None
        try:
            # Read-only Mode applies without a reload, so a control created
            # before it was switched on (or a command queued on this lock)
            # still lands here: refuse it at the last step before the car.
            if self.is_read_only():
                raise ServiceValidationError(
                    "Read-only mode is enabled. Disable it in the integration "
                    "options to send vehicle commands.",
                    translation_domain=DOMAIN,
                    translation_key="read_only_mode_active",
                )
            await self._dispatch_cmd_locked(vin, method, **kwargs)
        finally:
            lock.release()
            # A companion command can trip the request-limit pause and stamps
            # the command gap; persist both now, not on the next poll, so a
            # restart in between keeps them. No-op for other channels.
            self._persist_companion_rate_limit()
        # b7 — refresh AFTER the command completes, OUTSIDE the lock and the
        # command's own error scope. A refresh/portal error must never be recorded as
        # a command failure (P2-twin) nor surfaced as a failed button press, and the
        # heavy multi-VIN refresh must not count against the command-lock budget (that
        # coupling is what used to trip the 60 s timeout). Awaited so callers still see
        # fresh state on return, but in its own guard so it can't masquerade as a
        # command error. Only reached on success — a failed dispatch re-raises out of
        # the finally above, exactly as before.
        try:
            await self.async_request_refresh()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "MyCupra Connect: post-command refresh failed for %s(%s) [%s]",
                method, mask_vin(vin), type(exc).__name__,
            )

    async def _dispatch_cmd_locked(self, vin: str, method: str, **kwargs: Any) -> None:
        """Run the command. The per-VIN per-class lock is already held.

        A refusal the client explains (``VehicleCommandError``) becomes a
        ``ServiceValidationError`` for the user. Everything else is re-raised
        unchanged, so a programming error stays visible as one.
        """
        from .cariad.exceptions import VehicleCommandError  # noqa: PLC0415

        try:
            await getattr(self._cariad_client, method)(vin, **kwargs)
        except VehicleCommandError as err:
            # The reason is prose written for the owner and is shown to them,
            # so it may go to the log as well.
            _LOGGER.error("MyCupra Connect: %s(%s) failed: %s", method, mask_vin(vin), err)
            # A refusal that carries its own translation (rule 9, an app build
            # not verified for commands) keeps it.
            cause = err.__cause__
            key = getattr(cause, "translation_key", None)
            if isinstance(key, str):
                raise ServiceValidationError(
                    str(err),
                    translation_domain=DOMAIN,
                    translation_key=key,
                    translation_placeholders=getattr(cause, "translation_placeholders", None),
                ) from err
            raise ServiceValidationError(str(err)) from err
        except Exception as err:
            # Class only: the text of an arbitrary error can carry a host.
            _LOGGER.error(
                "MyCupra Connect: %s(%s) failed: %s",
                method, mask_vin(vin), type(err).__name__,
            )
            raise
        _LOGGER.debug("MyCupra Connect: %s(%s) OK", method, mask_vin(vin))

    async def async_start_window_heating(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI for window heating switch.
        await self._cariad_cmd_optimistic(
            vin, "command_start_window_heating",
            optimistic={"window_heating_front": True},
        )

    async def async_stop_window_heating(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI.
        await self._cariad_cmd_optimistic(
            vin, "command_stop_window_heating",
            optimistic={"window_heating_front": False},
        )

