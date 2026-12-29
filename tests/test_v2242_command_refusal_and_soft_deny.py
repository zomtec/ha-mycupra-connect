# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.24.2 — an explainable refusal must not look like a crash, and a bare
401 must not silence a car for half a day.

Both came out of investigating reports that VW EU users had "lost two-way
control". That premise did not survive the sweep (three users, three different
losses, two channels, and no evidence of a VW-side MBB revocation), but two
real defects turned up on the way.

1. ``VehicleCommandError`` was left behind when ``SpinError`` got its clean
   surfacing in v2.17.1. Both are ``CariadError`` and neither is an ``APIError``,
   so it fell through the dispatcher's "not APIError → re-raise raw" branch and
   Home Assistant logged "Unexpected exception" with a traceback. The usual way
   to reach it is a gateway-denied MBB operationList, where the message is
   already a full explanation. A refusal we can state in one sentence should not
   read to the user as a crash — which is very likely part of why these reports
   sounded more dramatic than the underlying situation.

2. The #909 deny-cooldown applied 12 h to ANY bare 401/403, not just to the
   explicit ``gw.error.authentication`` verdict. That verdict really is an
   enrolment decision and deserves the long cooldown. A bare 401 does not: it
   also covers an expiring session and a gateway having a bad minute, so a
   single unlucky response could keep a working car quiet for half a day.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

VIN = "WVWZZZAUZFW000000"


# ── 1. a denied command explains itself ─────────────────────────────────────


def _coord(raises: BaseException | None):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    client = MagicMock()
    client.command_lock = AsyncMock(side_effect=raises)
    c._cariad_client = client
    c.async_request_refresh = AsyncMock()
    c.record_command_success = MagicMock()
    c.record_command_failure = MagicMock()
    return c


async def _dispatch(coord):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    await VagConnectCoordinator._dispatch_cmd_locked(coord, VIN, "command_lock")


@pytest.mark.asyncio
async def test_denied_command_surfaces_as_a_clean_validation_error() -> None:
    """THE fix. Before this it was a raw traceback in the HA log."""
    from custom_components.mycupra_connect.cariad.exceptions import VehicleCommandError

    c = _coord(VehicleCommandError(
        "command_lock",
        "rlu_v1 not available on this vehicle (not in the operationList)",
    ))
    with pytest.raises(ServiceValidationError):
        await _dispatch(c)


@pytest.mark.asyncio
async def test_the_explanation_survives_into_the_message() -> None:
    # Trading a traceback for a shrug would be no improvement: the sentence that
    # explains WHY is the whole value of this error.
    from custom_components.mycupra_connect.cariad.exceptions import VehicleCommandError

    c = _coord(VehicleCommandError(
        "command_lock", "rlu_v1 not available on this vehicle"))
    with pytest.raises(ServiceValidationError) as ei:
        await _dispatch(c)
    assert "not available on this vehicle" in str(ei.value)


@pytest.mark.asyncio
async def test_a_validation_error_is_still_a_ha_error() -> None:
    # ServiceValidationError subclasses HomeAssistantError, so callers that
    # catch the broader type keep working.
    from custom_components.mycupra_connect.cariad.exceptions import VehicleCommandError

    c = _coord(VehicleCommandError("command_lock", "nope"))
    with pytest.raises(HomeAssistantError):
        await _dispatch(c)


# ── 2. only an explicit gateway verdict earns the long cooldown ─────────────
