# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The consent-skip callback is a request target named by a remote party.

Both consent-skip methods — the IDK one and the EU Data Act port of it — read
``callback=`` out of the URL of the page they landed on and then FETCH it with
the client's own headers. Nothing checked where it pointed. ``urljoin`` returns
an absolute URL unchanged, so a ``callback=https://elsewhere/`` on a consent
page turned into a request issued from the owner's Home Assistant to a host of
someone else's choosing.

This is not a hypothetical shape to worry about in the abstract: both reference
implementations the portal operator points maintainers at validate that target,
and the ioBroker one added exactly this validation on 2026-10-08.

**The refusal is deliberately generous, because the likelier harm is a false
refusal.** Rejecting a legitimate callback ends the login in
``MarketingConsentError``, and that is certain where a diversion is
hypothetical. Three targets are accepted: the host that served the consent page
(which is what every relative callback resolves to, and what the brand IDPs
are), ``vwgroup.io`` with its subdomains, and the portal's own host.

The same file carried two more guards of this class on the cookie path, written
as ``"vwgroup.io" not in domain``. A substring test admits
``vwgroup.io.attacker.com`` and ``evil-vwgroup.io``; the import side would have
restored such a cookie into the jar and then sent it to that host. The correct
form was already documented a few hundred lines away in another module (#632) —
these two copies had been left behind.
"""
from __future__ import annotations




# ── all four sites, pinned structurally ──────────────────────────────────────
def test_no_substring_host_test_survives_in_the_auth_modules() -> None:
    """The form that was wrong, searched for by its shape rather than by its
    line number. ``"vwgroup.io" not in domain`` is the exact text that admitted
    a lookalike host, and the correct boundary check now exists as a helper, so
    a reappearance is a regression and not a style choice.
    """
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent / "custom_components"
    offenders: list[str] = []
    for path in (root / "mycupra_connect").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for num, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if '"vwgroup.io" not in' in stripped or "'vwgroup.io' not in" in stripped:
                offenders.append(f"{path.name}:{num}")
    assert not offenders, (
        "a substring host test is back — it admits vwgroup.io.attacker.com: "
        f"{offenders}"
    )
