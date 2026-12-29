"""v2.20.0 — groundwork fixes mined from the issue tracker.

- mask_email: account identifier must never appear verbatim in logs (#709).
- seat_cupra persistent-403: log ONCE on crossing the threshold (not ~18×/poll)
  and with the honest device-attestation wording, not the stale "check for an
  integration update" that sent attestation-walled users chasing a phantom fix
  (#779, rmalbrecht's CUPRA Born still 403'd "Forbidden device detected" after
  the header bump).
"""

from __future__ import annotations


import pytest

from custom_components.mycupra_connect.cariad._util import mask_email


# ── mask_email (#709) ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("user@example.com", "u***@***.com"),
        ("prash@googlemail.co.uk", "p***@***.uk"),
        ("plainusername", "p***"),  # no @ → opaque username
        ("", "***"),
        (None, "***"),
    ],
)
def test_mask_email(value: str | None, expected: str) -> None:
    assert mask_email(value) == expected


def test_mask_email_never_contains_full_local_or_domain() -> None:
    out = mask_email("johndoe@secretdomain.com")
    assert "johndoe" not in out
    assert "secretdomain" not in out


# ── seat_cupra persistent-403 (#779) ────────────────────────────────────
