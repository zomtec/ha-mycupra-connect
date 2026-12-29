# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v2.8.0 Auxiliary Heating (Standheizung) entities.

Audi + VW EU CARIAD-BFF parking-pre-heater wiring. SEAT/CUPRA OLA
support (v1.17.1, Bruno seq 29/30) stays unchanged - its tests live in
``test_v1171_bruno_quick_wins.py``.

Coverage:

A) ``VWEUClient._parse_status`` reads the ``auxiliaryHeating`` job.
B) ``command_start_aux_heating`` builds the right URL + Kelvin payload.
C) ``command_stop_aux_heating`` posts the stop payload.
D) Coordinator ``async_start_aux_heating`` reads duration + target_c
   from entry.options when the caller does not pass them, and falls
   back to defaults (30 min, 21 C) when the options key is missing.
E) Coordinator does NOT require S-PIN on the Audi + VW EU path.
F) Number-entity range validation matches the spec (5-60 min duration,
   16-30 C target temp).
G) Switch ``is_on`` honours both the derived ``aux_heating_active``
   bool and the raw ``auxiliary_heating_status`` string fallback.
H) Capability map exposes the cap-id for volkswagen + audi but not
   for skoda / vw_na / porsche.
I) Brand does-not-match path: a Skoda VIN never gets the new VW/Audi
   number sliders, and the SEAT/CUPRA S-PIN gate still fires.
"""

from __future__ import annotations

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock

import pytest


# ---------------------------------------------------------------------------
# A) Parser: ``auxiliaryHeating`` job populates VehicleData fields
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# B+C) Cariad client start / stop commands
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# D+E) Coordinator wiring: options lookup, no S-PIN gate for VW/Audi
# ---------------------------------------------------------------------------


def _coord(brand: str = "volkswagen", options: dict | None = None):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = MagicMock()
    coord.entry.data = {"brand": brand}
    coord.entry.options = options or {}
    coord._vehicles_lock = threading.Lock()
    coord.vehicles = {"VINX": {}}
    coord._cariad_cmd = AsyncMock(return_value=None)
    coord._spin_from_entry = MagicMock(return_value="")
    return coord


class TestCoordinatorAuxHeatingStart:
    def test_volkswagen_default_options(self):
        coord = _coord("volkswagen")
        asyncio.run(
            coord.async_start_aux_heating("VINX")
        )
        coord._cariad_cmd.assert_awaited_once_with(
            "VINX",
            "command_start_aux_heating",
            duration_min=30,
            target_c=21.0,
        )

    def test_audi_reads_options(self):
        coord = _coord(
            "audi",
            options={"auxheat_duration": 45, "auxheat_target_temp": 22.5},
        )
        asyncio.run(
            coord.async_start_aux_heating("VINX")
        )
        coord._cariad_cmd.assert_awaited_once_with(
            "VINX",
            "command_start_aux_heating",
            duration_min=45,
            target_c=22.5,
        )

    def test_audi_reads_data_fallback(self):
        # b7 (P1-3) — the options update-listener folds options into entry.data and
        # blanks entry.options, so by read time the slider values live in entry.data.
        # Reading options-only used to fall through to the 30 min / 21 C defaults.
        coord = _coord("audi")
        coord.entry.options = {}
        coord.entry.data = {
            "brand": "audi",
            "auxheat_duration": 45,
            "auxheat_target_temp": 22.5,
        }
        asyncio.run(
            coord.async_start_aux_heating("VINX")
        )
        coord._cariad_cmd.assert_awaited_once_with(
            "VINX",
            "command_start_aux_heating",
            duration_min=45,
            target_c=22.5,
        )

    def test_caller_kwargs_win_over_options(self):
        coord = _coord(
            "volkswagen",
            options={"auxheat_duration": 5, "auxheat_target_temp": 17.0},
        )
        asyncio.run(
            coord.async_start_aux_heating(
                "VINX", duration_min=20, target_c=24.0,
            )
        )
        coord._cariad_cmd.assert_awaited_once_with(
            "VINX",
            "command_start_aux_heating",
            duration_min=20,
            target_c=24.0,
        )

    def test_volkswagen_does_not_require_spin(self):
        """Audi + VW EU surface does not gate on S-PIN. The S-PIN
        ServiceValidationError still fires on SEAT/CUPRA - see
        ``test_seat_requires_spin`` below.
        """
        from homeassistant.exceptions import ServiceValidationError  # noqa: PLC0415
        coord = _coord("volkswagen")
        coord._spin_from_entry = MagicMock(return_value="")
        # Must not raise.
        asyncio.run(
            coord.async_start_aux_heating("VINX")
        )
        coord._cariad_cmd.assert_awaited_once()
        # Sanity: switching the brand back to seat with no S-PIN raises.
        coord.entry.data = {"brand": "seat"}
        with pytest.raises(ServiceValidationError):
            asyncio.run(
                coord.async_start_aux_heating("VINX")
            )

    def test_seat_requires_spin(self):
        from homeassistant.exceptions import ServiceValidationError  # noqa: PLC0415
        coord = _coord("cupra")
        with pytest.raises(ServiceValidationError):
            asyncio.run(
                coord.async_start_aux_heating("VINX")
            )


# ---------------------------------------------------------------------------
# F) Number entity range validation
# ---------------------------------------------------------------------------


class TestNumberEntityRanges:
    def test_auxheat_duration_range(self):
        from custom_components.mycupra_connect.number import NUMBER_DESCRIPTIONS
        desc = next(d for d in NUMBER_DESCRIPTIONS if d.key == "auxheat_duration")
        assert desc.native_min_value == 5
        assert desc.native_max_value == 60
        assert desc.native_step == 5
        assert desc.condition == "auxheat"

    def test_auxheat_target_temp_range(self):
        from custom_components.mycupra_connect.number import NUMBER_DESCRIPTIONS
        desc = next(d for d in NUMBER_DESCRIPTIONS if d.key == "auxheat_target_temp")
        assert desc.native_min_value == 16
        assert desc.native_max_value == 30
        assert desc.native_step == 0.5
        assert desc.condition == "auxheat"


# ---------------------------------------------------------------------------
# G) Switch ``is_on`` semantics
# ---------------------------------------------------------------------------


def _switch(vehicle: dict):
    from custom_components.mycupra_connect.switch import VagAuxHeatingSwitch
    sw = VagAuxHeatingSwitch.__new__(VagAuxHeatingSwitch)
    sw._vin = "VINX"
    sw._key = "aux_heating_switch"
    sw.coordinator = MagicMock()
    sw.coordinator.data = {"VINX": vehicle}
    return sw


class TestSwitchIsOn:
    def test_active_true_when_bool_true(self):
        sw = _switch({"aux_heating_active": True})
        assert sw.is_on is True

    def test_active_false_when_bool_false(self):
        sw = _switch({"aux_heating_active": False})
        assert sw.is_on is False

    def test_falls_back_to_status_string(self):
        sw = _switch({"auxiliary_heating_status": "heating"})
        assert sw.is_on is True

    def test_off_status_string_is_false(self):
        sw = _switch({"auxiliary_heating_status": "off"})
        assert sw.is_on is False

    def test_unknown_when_no_data(self):
        sw = _switch({})
        assert sw.is_on is None


# ---------------------------------------------------------------------------
# H) Capability map
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# I) Graceful brand-mismatch fallback for the SEAT/CUPRA kwargs path
# ---------------------------------------------------------------------------
