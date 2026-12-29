# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for VagConnect config flow — setup, reauth, reconfigure."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch


from custom_components.mycupra_connect.const import (
    CONF_SCAN_INTERVAL, CONF_SPIN,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _mock_coordinator():
    """Return a coordinator mock that succeeds setup with one EV."""
    coord = MagicMock()
    coord.async_setup = AsyncMock(return_value=True)
    coord.async_set_updated_data = MagicMock()
    coord.async_shutdown = AsyncMock()
    coord.vehicles = {"WAUZZZ4G7EN123456": {"model": "Q4 e-tron", "vin": "WAUZZZ4G7EN123456"}}
    return coord


# ── Config Flow: async_step_user ──────────────────────────────────────────────

# ── Config Flow: error key mapping ────────────────────────────────────────────

# ── Options flow ──────────────────────────────────────────────────────────────

class TestOptionsFlow:
    """Test options flow shows form and saves correctly."""

    def test_options_flow_shows_form(self):
        import asyncio
        from custom_components.mycupra_connect.config_flow import VagConnectOptionsFlow

        entry = MagicMock()
        entry.data = {CONF_SCAN_INTERVAL: 5, CONF_SPIN: ""}
        flow = VagConnectOptionsFlow(entry)
        result = asyncio.run(
            flow.async_step_init(None)
        )
        assert result["type"] == "form"
        assert result["step_id"] == "init"

    def test_options_flow_saves_on_submit(self):
        import asyncio
        from custom_components.mycupra_connect.config_flow import VagConnectOptionsFlow

        entry = MagicMock()
        entry.data = {CONF_SCAN_INTERVAL: 5, CONF_SPIN: ""}
        flow = VagConnectOptionsFlow(entry)
        with patch.object(flow, "async_create_entry", return_value={"type": "create_entry"}) as mock_save:
            asyncio.run(
                flow.async_step_init({CONF_SCAN_INTERVAL: 15, CONF_SPIN: "9999"})
            )
        saved = mock_save.call_args.kwargs["data"]
        assert saved == {
            CONF_SCAN_INTERVAL: 15, CONF_SPIN: "9999", "abrp_api_key": "", "abrp_user_token": "",
        }


# ── Validate credentials ──────────────────────────────────────────────────────
