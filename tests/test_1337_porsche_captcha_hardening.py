# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1337 — hardening of the Porsche captcha config-flow step (G1/G3/G4/G7).

Covers the in-flow GitHub report affordance (must be PII-free), the bounded
captcha loop (cooldown abort after repeated challenges — repeated failures have
locked Porsche accounts), clean give-up aborts instead of re-showing a consumed
captcha, the blank-submit guard, the transient network re-show, and that
Reconfigure now survives a captcha instead of propagating it uncaught.
"""
from __future__ import annotations




# ── v4.7.8: the wall names its screen (exception → ValueError → report) ───────
def test_wall_error_carries_screen_and_marker_in_message() -> None:
    from custom_components.mycupra_connect.cariad.exceptions import PorscheLoginWallError
    err = PorscheLoginWallError("my.porsche.com/unknown", "title='Consent'; markers=consent")
    assert err.screen == "my.porsche.com/unknown"
    assert "my.porsche.com/unknown" in str(err)   # the WARNING line names it now
    assert "consent" in str(err)
    assert PorscheLoginWallError().screen == ""  # no-arg construction still fine
