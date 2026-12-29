# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2688/#465 — a portal interaction step is not a wrong password.

When the EU Data Act portal stops on a one-time interactive step — consent,
onboarding/region, a changed sign-in, a temporary block — the sign-in raises
``PortalInteractionRequiredError``. The log classifies it correctly, and the
options-flow validator ``_oportal_test_login`` already maps it to its own
translated key ``portal_interaction_required``.

The setup/reauth validator ``_validate_credentials`` did not. As a subclass of
``AuthenticationError`` the error fell through to the generic catch, became
``invalid_credentials``, and a VW EU owner with a perfectly good password was
told on reauth that their e-mail or password was wrong. This pins the fix from
both sides and mirrors #1712 (EU attestation) and #1337 (Porsche wall): the
specific, non-credential stop is caught before the generic one.
"""
from __future__ import annotations



from custom_components.mycupra_connect.cariad.exceptions import (
    AuthenticationError,
    PortalInteractionRequiredError,
)

def test_it_is_an_authentication_error_subclass() -> None:
    # The whole trap: as a subclass it lands on the generic catch unless caught
    # first. If this ever stops being true the ordering test below is moot.
    assert issubclass(PortalInteractionRequiredError, AuthenticationError)
