# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1932/#1933 — the attestation notice asserted a diagnosis the code never made.

The tail read: the EU Data Act portal "did not work for **this account**
either: check in the portal that data sharing is enabled for your car."

Nothing establishes that. At that point the code knows only that the fallback
returned no data; it cannot see whether the portal refused this account or was
simply unreachable. On 2026-10-22 VW let the portal's TLS certificate expire,
and this sentence sent @RaAdNe and @mathiasolofsson87 through consent settings
that were already correct. @RaAdNe filed the wording itself as the bug.

It now states what is known — the fallback delivered nothing — and gives the
one check that separates the two causes: does the portal load in a browser.

**What these tests do not do.** They cannot judge a translation. Ten of the
twelve locales are the maintainer's own work and no native speaker has read
them; the mirror check below only proves a locale was not left carrying the
English source. A wrong-but-fluent translation would pass here.
"""
from __future__ import annotations

import pathlib


_PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components/mycupra_connect"


_LOCALES = sorted((_PKG / "translations").glob("*.json"))

# ── the English source, which is the one text these tests can judge ────────


# ── the mirror rule CONTRIBUTING.md states ─────────────────────────────────


def test_every_locale_is_present() -> None:
    """CONTRIBUTING.md: strings.json is the English source of truth and every
    change is mirrored into all 12 language files. Pinned so a dropped locale
    is a failure rather than a silently English repair card."""
    assert len(_LOCALES) == 12, [p.name for p in _LOCALES]
