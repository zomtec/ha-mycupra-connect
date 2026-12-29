# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1843 — two cars, two accounts, two identical notices and no way to tell them apart.

@kalwados runs two vehicles on two different e-mail addresses. When the
volkswagen.de read channel needs a re-login he gets the notice twice, and
neither copy said which car it was about, so he could not tell which password
belonged to which. He asked for the last six characters of the VIN.

The gap was already admitted in the code: raise_issue_supplementary_reauth's own
docstring says what the Fix button saves is "the six steps between seeing this
notice and reaching the login form, including having to guess WHICH entry it
refers to when several are configured". The button removed the walk to Settings.
It did not remove the guess.

Six characters and not the whole VIN, via the same mask_vin this project already
uses for logs and diagnostics: a full VIN ties to registration and ownership
records and does not belong in text a user may screenshot into an issue.
"""
from __future__ import annotations




def test_the_full_vin_is_not_what_gets_shown() -> None:
    """The guard against the obvious wrong fix. Asserted on mask_vin's output
    rather than on a hand-written string, so it still holds if the masking
    convention changes."""
    from custom_components.mycupra_connect.cariad._util import mask_vin

    vin = "WVWZZZ000M0000001"
    shown = mask_vin(vin)
    assert vin not in shown
    assert shown.endswith(vin[-6:])
    assert len(shown.replace("*", "")) == 6
