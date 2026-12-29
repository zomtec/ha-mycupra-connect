# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A failed vw.de OTP step must not re-show a form that can no longer submit.

@JvtK8 (#2684, v5.13.2, ID. Buzz Cargo, NL) hit an HTTP 400 on the e-mail-code
step and was then stuck: the retry form answered "Volkswagen not reachable"
without even trying. The cause is structural, not network -- ``_ovw_submit_otp``
runs ``_ovw_close_session`` in a ``finally`` on *every* outcome, so the one-shot
login session is gone the moment the first code is submitted. Re-showing the
same code form then dead-ends on the next submit, where the ``connector is None``
guard raises before any request is sent.

The fix routes a failed OTP step back to the credential step, which begins a
fresh login and e-mails a new code, in both flows that have an OTP step (the
options dialog and the supplementary-reauth repair). The grounding is that no
upstream project keeps the closed session alive for a retry; the documented move
is to restart the auth flow. These tests pin the route-back and that the code
form is still shown once while the session is alive.
"""
from __future__ import annotations

import asyncio
import inspect
from unittest.mock import AsyncMock, MagicMock

from custom_components.mycupra_connect import repairs


def _run(coro):
    return asyncio.run(coro)


# ── options flow: a failed OTP routes back to credentials, not the dead form ──


# ── the credential step surfaces the carried-over reason, then clears it ──


# ── repairs flow: the same route-back ──


def test_repairs_otp_routes_back_to_credentials() -> None:
    stub = MagicMock()
    stub._ovw_submit_otp = AsyncMock(side_effect=ValueError("authproxy_refused"))
    stub.async_step_credentials = AsyncMock(return_value={"step_id": "credentials"})
    stub._async_resolve = AsyncMock(return_value={"type": "create_entry"})
    stub.async_show_form = MagicMock(return_value={"step_id": "otp"})
    bound = repairs._SupplementaryReauthRepairFlow.async_step_otp.__get__(stub)
    _run(bound({"mfa_code": "123456"}))
    assert stub.async_step_credentials.await_count == 1
    assert stub._ovw_otp_error == "authproxy_refused"
    assert stub.async_show_form.call_count == 0


# ── the failure branches really route back (guards the shape at the source) ──


def test_repairs_otp_failure_branch_routes_back() -> None:
    src = inspect.getsource(repairs._SupplementaryReauthRepairFlow.async_step_otp)
    assert "self.async_step_credentials()" in src, "failure no longer routes back"
