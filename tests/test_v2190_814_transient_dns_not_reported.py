# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.19.0 (#814) — a transient DNS/network error must NOT be error-reported.

#814 was an auto-filed Error Reporter issue whose 3 errors were all
``ClientConnectorDNSError: Timeout while contacting DNS servers`` — the user's HA
box failing to resolve ``emea.bff.cariad.digital``. base._request retries those,
then raises ``APIError(0, url, "transient: ...")``. The poll handler previously
only de-escalated 5xx (``status >= 500``), so the status-0 transient network
error fell through and got escalated to the public Error Reporter — noise, not a
bug. ``_is_selfhealing_poll_error`` now catches it.
"""
from __future__ import annotations

import asyncio

import pytest
from aiohttp import ClientConnectorError, ClientPayloadError, ServerDisconnectedError

from custom_components.mycupra_connect.coordinator import _is_selfhealing_poll_error


def test_parse_and_other_exceptions_still_reported() -> None:
    assert _is_selfhealing_poll_error(ValueError("bad parse")) is False
    assert _is_selfhealing_poll_error(KeyError("missing")) is False


# ── #1959 — the RAW exception, from a client that is not base ────────────────
#
# #814 above was fixed for the shape ``base._request`` produces: an ``APIError``
# with status 0 and a ``"transient:"`` body. Every branch in the classifier
# tested an ``APIError``, so the fix only reached the clients that go through
# base.
#
# **Five of the fifteen clients do not** build on it: PlugAndPlay and WCG (the
# dongle cloud), Porsche, Skoda-official and VW-NA each have their own request
# path, verified by resolving the real MRO rather than grepping for
# ``(CariadBaseClient)`` — an earlier grep called every client standalone because
# it missed indirect inheritance.
#
# But "does not inherit" is not the same question as "lets the exception
# through", and only the second one matters here. Measured per client:
#
#   dongle cloud, Skoda-official  convert nothing  -> all four classes arrive raw
#   VW-NA                         catches 3 of 4   -> leaks ClientPayloadError
#   Porsche                       retries, then raises the tagged APIError
#
# So the gap is real on two clients and partial on a third; Porsche was already
# covered by the #814 branch above. The guard is still written for the whole
# tuple, because it costs nothing and a client added later inherits the cover.
#
# That filed #1959: one "Connection reset by peer" against the dongle cloud, on
# one car, over two days. Ordinary internet, presented as a defect — and noise
# in that report teaches people to ignore the next one.


class _ConnKey:
    """The minimum aiohttp needs to build a ClientConnectorError."""

    host = "prod.acpp.cariad.digital"
    port = 443
    ssl = True

    def __repr__(self) -> str:
        return self.host


@pytest.mark.parametrize(
    ("err", "what"),
    [
        (ClientConnectorError(_ConnKey(), OSError("Connection reset by peer")),
         "the #1959 reset against the dongle cloud"),
        (ServerDisconnectedError(), "a mid-stream disconnect"),
        (ClientPayloadError("truncated"), "a truncated response body"),
        (asyncio.TimeoutError(), "a request timeout"),
    ],
    ids=["connector-reset", "disconnected", "payload", "timeout"],
)
def test_1959_a_raw_transient_from_a_standalone_client_is_self_healing(
    err: Exception, what: str
) -> None:
    assert _is_selfhealing_poll_error(err) is True, (
        f"{what} would be escalated to the public Error Reporter"
    )


def test_1959_an_os_error_is_not_blanket_suppressed() -> None:
    """``ClientConnectorError`` wraps an ``OSError``, but a bare ``OSError``
    reaching the poll handler is not the same thing — it could be a local file
    or permission failure, which IS worth reporting. The guard must test the
    aiohttp classes, not their cause."""
    assert _is_selfhealing_poll_error(OSError("Connection reset by peer")) is False
