# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for VagConnect config flow — setup, reauth, reconfigure."""
from __future__ import annotations

from unittest.mock import MagicMock, patch


from custom_components.mycupra_connect.const import (
    CONF_SCAN_INTERVAL,
)


# ── Options flow ──────────────────────────────────────────────────────────────

class TestOptionsFlow:
    """Test options flow shows form and saves correctly."""

    def test_options_flow_shows_form(self):
        import asyncio
        from custom_components.mycupra_connect.config_flow import VagConnectOptionsFlow

        entry = MagicMock()
        entry.data = {CONF_SCAN_INTERVAL: 5}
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
        entry.data = {CONF_SCAN_INTERVAL: 5}
        flow = VagConnectOptionsFlow(entry)
        with patch.object(flow, "async_create_entry", return_value={"type": "create_entry"}) as mock_save:
            asyncio.run(
                flow.async_step_init({CONF_SCAN_INTERVAL: 15})
            )
        saved = mock_save.call_args.kwargs["data"]
        assert saved == {CONF_SCAN_INTERVAL: 15}
