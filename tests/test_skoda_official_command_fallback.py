# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Škoda commands survive mysmob refusing them — six of them, and only safely.

Every Škoda command goes through mysmob today, and mysmob is expected to be
retired. The official public API implements six of the same commands, and
nothing in the integration has ever called them. This is the bridge, shaped like
the Audi BFF → MBB precedent next to it.

The tests that matter here are the ones about NOT firing. A command fallback is
a machine for sending a physical instruction to a car twice, and this repository
has already fixed that bug once (the b7 note in ``_cariad_cmd``: a timeout
re-dispatched a non-idempotent charge/unlock/aux-heat). So the gate is pinned
from both sides: the three refusals that prove nothing was actuated fire it, and
everything else — above all 5xx and the transient ``APIError(0)``, which
``base._request`` has already retried up to three times — must not.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

VIN = "TMBJJ7NE0J0123456"


# ── fixtures ────────────────────────────────────────────────────────────────


class _Official:
    """Stand-in for the official client, with the attributes the gate reads."""

    def __init__(self, *, raises: BaseException | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self._raises = raises

    async def _run(self, name: str, vin: str) -> bool:
        self.calls.append((name, vin))
        if self._raises is not None:
            raise self._raises
        return True

    def __getattr__(self, name: str) -> Any:
        if name.startswith("command_"):
            async def _cmd(vin: str) -> bool:
                return await self._run(name, vin)
            return _cmd
        raise AttributeError(name)


def _coord(
    *,
    mysmob_raises: BaseException | None,
    official: _Official | None,
    brand: str = "skoda",
    mode: str = "auto",
    method: str = "command_start_charging",
):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    client = MagicMock()
    setattr(client, method, AsyncMock(side_effect=mysmob_raises))
    client.official_command_connector = MagicMock(return_value=official)
    c._cariad_client = client
    c.entry = MagicMock()
    c.entry.data = {"brand": brand}
    c._skoda_official_mode = MagicMock(return_value=mode)
    c.async_request_refresh = AsyncMock()
    c.record_command_success = MagicMock()
    c.record_command_failure = MagicMock()
    return c


async def _dispatch(coord, method: str = "command_start_charging", **kwargs: Any):
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    await VagConnectCoordinator._dispatch_cmd_locked(coord, VIN, method, **kwargs)


def _api_error(status: int):
    from custom_components.mycupra_connect.cariad.exceptions import APIError

    return APIError(status, "https://mysmob.invalid/x", "body")


# ── the double-send rule ────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_a_refusal_that_proves_nothing_happened_is_retried(status: int) -> None:
    official = _Official()
    coord = _coord(mysmob_raises=_api_error(status), official=official)

    await _dispatch(coord)

    assert official.calls == [("command_start_charging", VIN)]
    coord.record_command_success.assert_called_once_with(VIN, "command_start_charging")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 502, 503, 504, 429, 430, 0])
async def test_a_failure_that_might_have_executed_is_never_retried(status: int) -> None:
    """base._request already retried 5xx and transients up to three times, so the
    car may well have received the command — a fallback here would be the fifth
    send of a non-idempotent instruction."""
    official = _Official()
    coord = _coord(mysmob_raises=_api_error(status), official=official)

    with pytest.raises(Exception):
        await _dispatch(coord)

    assert official.calls == []


@pytest.mark.asyncio
async def test_the_official_channel_is_tried_exactly_once() -> None:
    official = _Official(raises=RuntimeError("official is down too"))
    coord = _coord(mysmob_raises=_api_error(404), official=official)

    with pytest.raises(Exception):
        await _dispatch(coord)

    assert len(official.calls) == 1


@pytest.mark.asyncio
async def test_the_original_error_surfaces_when_both_channels_fail() -> None:
    """Never the fallback's error: the user's problem is the primary channel."""
    from custom_components.mycupra_connect.cariad.exceptions import AuthenticationError

    official = _Official(raises=AuthenticationError("Škoda official API: no API key"))
    coord = _coord(mysmob_raises=_api_error(403), official=official)

    with pytest.raises(HomeAssistantError) as caught:
        await _dispatch(coord)

    # the official client's AuthenticationError is a CariadError, not an
    # APIError — escaping would show a traceback for a button press
    assert not isinstance(caught.value, AuthenticationError)


# ── what is covered, and what must not be ───────────────────────────────────


def test_the_covered_set_is_exactly_the_six_matching_commands() -> None:
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    assert VagConnectCoordinator._SKODA_OFFICIAL_COMMANDS == frozenset({
        "command_start_charging",
        "command_stop_charging",
        "command_start_climate",
        "command_stop_climate",
        "command_start_active_ventilation",
        "command_stop_active_ventilation",
    })
    # lock/unlock have no official route at all; aux heating has one but a
    # different signature and an entry-wide S-PIN
    for absent in (
        "command_lock", "command_unlock", "command_start_aux_heating",
        "command_set_climate_temperature",
    ):
        assert absent not in VagConnectCoordinator._SKODA_OFFICIAL_COMMANDS


@pytest.mark.asyncio
async def test_an_uncovered_command_is_not_retried() -> None:
    official = _Official()
    coord = _coord(mysmob_raises=_api_error(404), official=official,
                   method="command_lock")

    with pytest.raises(Exception):
        await _dispatch(coord, "command_lock")

    assert official.calls == []


@pytest.mark.asyncio
async def test_any_kwarg_blocks_the_fallback() -> None:
    """The official signatures take vin only. A blind splat would raise
    TypeError, which leaves the dispatcher as a raw traceback."""
    official = _Official()
    coord = _coord(mysmob_raises=_api_error(404), official=official,
                   method="command_start_climate")

    with pytest.raises(Exception) as caught:
        await _dispatch(coord, "command_start_climate", target_c=21.0)

    assert official.calls == []
    assert not isinstance(caught.value, TypeError)


# ── the gates that are easy to get wrong ────────────────────────────────────


@pytest.mark.asyncio
async def test_a_mock_client_does_not_vivify_the_gate_open() -> None:
    """The gate reads the entry first. Reading the client first would pass on a
    MagicMock, and most of this suite's coordinators are MagicMocks."""
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    c = VagConnectCoordinator.__new__(VagConnectCoordinator)
    c._cariad_client = MagicMock()  # auto-vivifies every attribute
    c._cariad_client.command_start_charging = AsyncMock(side_effect=_api_error(404))
    c.entry = MagicMock()
    c.entry.data = {}  # no brand
    c.async_request_refresh = AsyncMock()
    c.record_command_success = MagicMock()
    c.record_command_failure = MagicMock()

    assert c._skoda_official_command_fallback(VIN, "command_start_charging",
                                              _api_error(404), {}) is None


@pytest.mark.asyncio
async def test_another_brand_never_reaches_the_skoda_bridge() -> None:
    official = _Official()
    coord = _coord(mysmob_raises=_api_error(403), official=official, brand="audi")

    with pytest.raises(Exception):
        await _dispatch(coord)

    assert official.calls == []


@pytest.mark.asyncio
async def test_mysmob_only_mode_means_mysmob_only() -> None:
    official = _Official()
    coord = _coord(mysmob_raises=_api_error(404), official=official,
                   mode="mysmob_only")

    with pytest.raises(Exception):
        await _dispatch(coord)

    assert official.calls == []


@pytest.mark.asyncio
async def test_no_armed_official_channel_changes_nothing() -> None:
    coord = _coord(mysmob_raises=_api_error(404), official=None)

    with pytest.raises(Exception):
        await _dispatch(coord)


# ── the shared quota ────────────────────────────────────────────────────────


# ── the companion fix, without which the fallback blinds the reads ──────────
