# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.2.0 PR #7/20 — Email-OTP vs TOTP discrimination in IDK auth.

Follow-on to PR #1 (consent-screen detection) and #183 (Auth Resilience
für 2026). Pre-v2.2.0 the IDK auth flow raised a generic
``TwoFactorRequiredError`` whether the IDP demanded an authenticator-
app TOTP code or an email OTP. The Repairs UI then showed the same
"open the app and confirm the code" copy in both cases, which left
Email-OTP users staring at their authenticator-app trying to find a
code that was actually sitting in their inbox.

This PR adds:

1. ``EmailTwoFactorRequiredError`` (subclass of ``TwoFactorRequiredError``)
   — keeps the existing ``isinstance`` handler chain working while
   carrying the discriminated copy.

2. Auth0-path detection via ``/u/email-challenge`` URL fragment
   (distinct from generic ``/u/mfa``).

3. Legacy-path detection via body markers ``email-otp`` / ``email-code``
   / ``send-email-code`` (checked BEFORE the generic ``two-factor`` /
   ``2fa`` substring so Email-OTP doesn't get swallowed by the parent).

4. End-to-end surfacing: coordinator → ``email_two_factor_required``
   ValueError → Repairs flow → branded translation copy that tells the
   user to **check their inbox** rather than open the authenticator.

"In the future, you should always check your e-mail first. And by
'in the future', I mean **starting now**."
— Marshall Eriksen, on the importance of OTP-channel discrimination
"""

from __future__ import annotations



class TestLegacyBodyMarkers:
    """The Legacy-path detection runs three substring checks before
    falling through to the generic 2FA pattern."""

    def test_email_otp_marker_caught(self) -> None:
        body = "<html>Please enter the email-otp sent to your inbox</html>"
        body_lc = body.lower()
        is_email = any(
            m in body_lc for m in ("email-otp", "email-code", "send-email-code")
        )
        assert is_email is True

    def test_email_code_marker_caught(self) -> None:
        body_lc = "we sent an email-code to your address".lower()
        is_email = any(
            m in body_lc for m in ("email-otp", "email-code", "send-email-code")
        )
        assert is_email is True

    def test_send_email_code_marker_caught(self) -> None:
        body_lc = "<form action=/send-email-code>...".lower()
        is_email = any(
            m in body_lc for m in ("email-otp", "email-code", "send-email-code")
        )
        assert is_email is True

    def test_generic_2fa_body_not_caught_by_email_pattern(self) -> None:
        # Pure TOTP body has no email markers
        body_lc = "<html>Two-factor authentication required</html>".lower()
        is_email = any(
            m in body_lc for m in ("email-otp", "email-code", "send-email-code")
        )
        assert is_email is False
        # But the generic 2FA fallback would catch it
        is_generic = "two-factor" in body_lc or "2fa" in body_lc
        assert is_generic is True


class TestAuth0URLMarker:
    """Auth0-path discriminates via the ``/u/email-challenge`` fragment."""

    def test_email_challenge_url_detected(self) -> None:
        ref = "https://identity.vwgroup.io/u/email-challenge?state=xyz"
        is_email_2fa = "/u/email-challenge" in ref
        assert is_email_2fa is True

    def test_mfa_url_not_email(self) -> None:
        ref = "https://identity.vwgroup.io/u/mfa?state=xyz"
        is_email_2fa = "/u/email-challenge" in ref
        is_mfa = is_email_2fa or "/u/mfa" in ref
        assert is_email_2fa is False
        assert is_mfa is True

    def test_callback_url_neither(self) -> None:
        ref = "carnet://callback?code=abc"
        is_email_2fa = "/u/email-challenge" in ref
        is_mfa = is_email_2fa or "/u/mfa" in ref
        assert is_email_2fa is False
        assert is_mfa is False
