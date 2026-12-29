# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Number entities for MyCupra Connect (charge target, poll and sync interval)."""

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    COMPANION_APP_SYNC_OFF,
    COMPANION_APP_SYNC_STEP,
    CONF_BRAND,
    CONF_COMPANION_APP_SYNC_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_COMPANION_APP_SYNC_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_COMPANION_APP_SYNC_INTERVAL,
    MIN_COMPANION_APP_SYNC_INTERVAL,
    MIN_SCAN_INTERVAL,
    SCAN_INTERVAL_LIMIT,
)
from .coordinator import VagConnectCoordinator
from .entity_base import (
    VagConnectEntity,
    register_dynamic_spawner,
)


@dataclass(frozen=True)
class VagNumberDescription(NumberEntityDescription):
    data_key: str = ""
    condition: str | None = None  # "electric" | None


NUMBER_DESCRIPTIONS: tuple[VagNumberDescription, ...] = (
    VagNumberDescription(
        key="target_soc",
        translation_key="target_soc",
        data_key="target_soc",
        native_unit_of_measurement=PERCENTAGE,
        device_class=NumberDeviceClass.BATTERY,
        native_min_value=10,
        native_max_value=100,
        native_step=5,
        mode=NumberMode.SLIDER,
        icon="mdi:battery-charging-high",
        condition="electric",
    ),
)


# b13 — platinum parallel-updates rule: the coordinator's background poll
# loop owns every API request, so entity updates need no throttling. HA reads
# this MODULE-level constant (an entity attr is a no-op).
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up number entities. v1.25.0 PR-C: dynamic listener spawn."""
    coordinator: VagConnectCoordinator = entry.runtime_data
    # v2.23.0 (#847) — the poll-interval slider is account-scoped (not per-VIN)
    # and useful to EVERY user, so create it BEFORE the read-only short-circuit
    # below: read-only / portal users are exactly the ones who want to tune how
    # often the integration polls the manufacturer backend.
    async_add_entities([VagConnectScanIntervalNumber(coordinator, entry)])
    # v1.12.0 (#63) — Read-only Mode: number sliders send commands, skip.
    if coordinator.is_read_only():
        return
    # #968 — a companion entry whose preset maps "Synchronise now" also gets a
    # vehicle-sync slider on the same settings device. It sits after the
    # read-only gate because a sync wakes the car.
    if _companion_can_sync(coordinator, entry):
        async_add_entities([VagConnectAppSyncIntervalNumber(coordinator, entry)])

    def _build_for_vin(vin: str, vehicle: dict) -> list:
        # The client must map the command: a companion client has only the
        # controls its brand preset confirms.
        if not coordinator.command_method_available("command_set_target_soc"):
            return []
        has_battery = vehicle.get("has_battery", False)
        return [
            VagConnectNumber(coordinator, vin, desc)
            for desc in NUMBER_DESCRIPTIONS
            if desc.condition != "electric" or has_battery
        ]

    register_dynamic_spawner(entry, coordinator, async_add_entities, _build_for_vin)


class VagConnectNumber(VagConnectEntity, NumberEntity):
    entity_description: VagNumberDescription

    def __init__(self, coordinator: VagConnectCoordinator, vin: str, description: VagNumberDescription) -> None:
        super().__init__(coordinator, vin, description.key)
        self.entity_description = description

    def _client_bounds(self) -> tuple[float, float, float] | None:
        """(min, max, step) when the client's control is narrower than the
        description's, e.g. the companion's 50 … 100 % slider in 10 % steps."""
        client = getattr(self.coordinator, "_cariad_client", None)
        bounds = getattr(client, "target_soc_bounds", None)
        return bounds if isinstance(bounds, tuple) and len(bounds) == 3 else None

    @property
    def native_min_value(self) -> float:
        bounds = self._client_bounds()
        return bounds[0] if bounds else super().native_min_value

    @property
    def native_max_value(self) -> float:
        bounds = self._client_bounds()
        return bounds[1] if bounds else super().native_max_value

    @property
    def native_step(self) -> float | None:
        bounds = self._client_bounds()
        return bounds[2] if bounds else super().native_step

    @property
    def native_value(self) -> float | None:
        val = self._vehicle.get(self.entity_description.data_key)
        try:
            return float(val) if val is not None else None
        except (TypeError, ValueError):
            return None

    async def async_set_native_value(self, value: float) -> None:
        """Send the new charge target."""
        await self.coordinator.async_set_target_soc(self._vin, int(value))


class VagConnectScanIntervalNumber(NumberEntity):
    """Config-entry-scoped poll-interval slider, in minutes.

    v2.23.0 (#847) — exposes the account poll interval as a Number so it can be
    driven from an HA automation (e.g. shorter by day, longer at night) to cut
    load on the manufacturer backend. It writes ``CONF_SCAN_INTERVAL`` into
    ``entry.options``; the update-listener folds that into ``entry.data`` and
    ``_poll_loop`` re-reads it live every iteration — no reload, no service.

    Unlike the per-VIN command sliders it is NOT tied to a vehicle: it lives on
    its own account-level service device and is created for EVERY entry,
    including read-only (portal) ones.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "scan_interval"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = MIN_SCAN_INTERVAL
    _attr_native_max_value = SCAN_INTERVAL_LIMIT
    _attr_native_step = 5
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:timer-cog-outline"

    def __init__(
        self, coordinator: VagConnectCoordinator, entry: ConfigEntry
    ) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_scan_interval"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_settings")},
            # #923 — distinct from the per-car device (named after the vehicle):
            # an identical "MyCupra Connect" name made users pick this account-
            # level settings device by mistake when downloading diagnostics (it
            # carries only config, so its diagnostics slice has no vehicle data).
            name="MyCupra Connect Settings",
            manufacturer="VW Group",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> float | None:
        # Options THEN data: the setter writes entry.options, but the
        # update-listener folds options into entry.data and blanks options, so
        # an options-only read would miss the stored value. Both are
        # MappingProxyType on a live HA (#806), so normalise to a real dict.
        options = dict(getattr(self._entry, "options", None) or {})
        data = dict(getattr(self._entry, "data", None) or {})
        val = options.get(CONF_SCAN_INTERVAL)
        if val is None:
            val = data.get(CONF_SCAN_INTERVAL)
        try:
            return float(val) if val is not None else float(DEFAULT_SCAN_INTERVAL)
        except (TypeError, ValueError):
            return float(DEFAULT_SCAN_INTERVAL)

    async def async_set_native_value(self, value: float) -> None:
        # Clamp to [MIN_SCAN_INTERVAL, native_max] as a belt against a raw
        # number.set_value service call bypassing the slider bounds — a too-low
        # interval would hammer the backend's request quota.
        clamped = max(MIN_SCAN_INTERVAL, min(int(value), int(self._attr_native_max_value)))
        current = dict(self._entry.options or {})
        current[CONF_SCAN_INTERVAL] = clamped
        self._coordinator.hass.config_entries.async_update_entry(
            self._entry, options=current,
        )
        self.async_write_ha_state()


def _settings_device(entry: ConfigEntry) -> DeviceInfo:
    """The account-level settings device both interval sliders live on."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_settings")},
        name="MyCupra Connect Settings",
        manufacturer="VW Group",
        entry_type=DeviceEntryType.SERVICE,
    )


def _companion_can_sync(coordinator: VagConnectCoordinator, entry: ConfigEntry) -> bool:
    """True for a companion entry whose brand preset maps "Synchronise now"."""
    from .companion.app_sync import preset_can_sync  # noqa: PLC0415

    return preset_can_sync(str(entry.data.get(CONF_BRAND, "")))


class VagConnectAppSyncIntervalNumber(NumberEntity):
    """How often the companion taps the app's "Synchronise now", in minutes.

    #968 — separate from the poll interval, which only re-reads the app screen.
    This one makes the car send fresh data (vehicle Settings → Synchronise now),
    so it runs on its own, slower clock; the coordinator's sync loop re-reads it
    at least once a minute, so a change applies without a reload. 0 is off.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "app_sync_interval"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = COMPANION_APP_SYNC_OFF
    _attr_native_max_value = MAX_COMPANION_APP_SYNC_INTERVAL
    _attr_native_step = COMPANION_APP_SYNC_STEP
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:car-clock"

    def __init__(
        self, coordinator: VagConnectCoordinator, entry: ConfigEntry
    ) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_app_sync_interval"
        self._attr_device_info = _settings_device(entry)
        # Home Assistant translates this value in the more-info dialog.
        self._attr_extra_state_attributes = {"note": "battery_protection"}

    @property
    def native_value(self) -> float:
        # Options THEN data, as for the poll interval: the update-listener folds
        # options into data.
        options = dict(getattr(self._entry, "options", None) or {})
        data = dict(getattr(self._entry, "data", None) or {})
        val = options.get(CONF_COMPANION_APP_SYNC_INTERVAL)
        if val is None:
            val = data.get(CONF_COMPANION_APP_SYNC_INTERVAL)
        try:
            return float(val) if val is not None else float(DEFAULT_COMPANION_APP_SYNC_INTERVAL)
        except (TypeError, ValueError):
            return float(DEFAULT_COMPANION_APP_SYNC_INTERVAL)

    async def async_set_native_value(self, value: float) -> None:
        # Clamp and snap: a raw number.set_value call can bypass the slider, and
        # a too-short interval is exactly what trips the battery protection.
        # 0 stays 0 (off); anything else is at least the 60 min floor.
        step = COMPANION_APP_SYNC_STEP
        snapped = int(round(float(value) / step)) * step
        clamped = COMPANION_APP_SYNC_OFF if snapped <= COMPANION_APP_SYNC_OFF else max(
            MIN_COMPANION_APP_SYNC_INTERVAL,
            min(snapped, MAX_COMPANION_APP_SYNC_INTERVAL),
        )
        current = dict(self._entry.options or {})
        current[CONF_COMPANION_APP_SYNC_INTERVAL] = clamped
        self._coordinator.hass.config_entries.async_update_entry(
            self._entry, options=current,
        )
        self.async_write_ha_state()
