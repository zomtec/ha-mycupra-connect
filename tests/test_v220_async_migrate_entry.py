# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.2.0 PR #4 — async_migrate_entry stub tests.

Pre-empts the HA Core deprecation cliff that hit competitors:
- upstream #728 (Invalid Credentials after every Core update)
- mitch-dc/volkswagen_we_connect_id #303 (Cannot login after HAOS 16.1)

Both projects silently broke when HA Core changed ConfigEntry data
serialisation. Without ``async_migrate_entry``, HA falls back to
"invalid credentials" with no actionable hint.

"Suit up!"  — Barney, before every HA Core release-train cliff
"""

from __future__ import annotations

from unittest.mock import MagicMock



class TestRuntimeDataLookup:
    """``_get_coordinator`` defensive against entries not yet loaded
    (startup race) using ``getattr(..., None)``."""

    def test_get_coordinator_skips_entry_without_runtime_data(self) -> None:
        from custom_components.mycupra_connect import _get_coordinator
        hass = MagicMock()
        # Entry without runtime_data (e.g. mid-setup)
        loading_entry = MagicMock(spec=[])
        hass.config_entries.async_entries.return_value = [loading_entry]
        result = _get_coordinator(hass, "VIN123")
        assert result is None

    def test_get_coordinator_returns_match(self) -> None:
        from custom_components.mycupra_connect import _get_coordinator
        hass = MagicMock()
        coord = MagicMock()
        coord.vehicles = {"VIN_ALPHA": {}, "VIN_BETA": {}}
        loaded_entry = MagicMock()
        loaded_entry.runtime_data = coord
        hass.config_entries.async_entries.return_value = [loaded_entry]
        result = _get_coordinator(hass, "VIN_BETA")
        assert result is coord

    def test_get_coordinator_returns_none_when_vin_unknown(self) -> None:
        from custom_components.mycupra_connect import _get_coordinator
        hass = MagicMock()
        coord = MagicMock()
        coord.vehicles = {"OTHER_VIN": {}}
        entry = MagicMock()
        entry.runtime_data = coord
        hass.config_entries.async_entries.return_value = [entry]
        result = _get_coordinator(hass, "VIN_NOT_FOUND")
        assert result is None
