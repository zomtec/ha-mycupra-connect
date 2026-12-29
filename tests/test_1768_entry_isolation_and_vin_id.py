# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1768 — two config entries must not share a cookie jar, and a repair id must
not carry a raw VIN.

A household ran two Volkswagen entries, one per spouse's account, and reported
that one car showed up in both hubs while the other vanished and neither
delivered data. It is ours, and it is NOT fixed here — see the separate issue. The brand
client is handed Home Assistant's SHARED aiohttp session, which has one cookie jar for the whole installation,
and the EU Data Act portal is a pure cookie session: both entries logged into
the same portal host, into the same jar, so the second login takes over the
first and both coordinators then read the same car. Isolating that needs a
private session, and Home Assistant's helper for one reaches into its frame
helper, which a mocked hass has never set up — so it is its own change with
its own tests, not a line in a privacy hotfix.

The same report exposed a second, worse thing. The reporter attached two
config-entry diagnostics, and both contained a full cleartext VIN — inside the
repair id ``<entry>_historical_timeout_<VIN>``. Home Assistant writes its own
issue registry into those diagnostics, so our VIN redaction never sees it. That
exact failure mode was found and fixed for the sibling ``stale_data`` id under
#1626, whose comment says it "has leaked a full VIN in a public Scout upload" —
and the fix was never applied here.
"""
from __future__ import annotations

import inspect
import re

from custom_components.mycupra_connect import stale_data_issue as repairs

VIN = "WVWZZZ1KZAW123456"


# ── the repair id ───────────────────────────────────────────────────────────


def test_no_repair_id_in_this_module_is_built_from_a_raw_vin() -> None:
    """The whole class of bug, not just the one instance. Creation sites only —
    deletes legitimately still name the legacy id."""
    src = inspect.getsource(repairs)
    creates = re.findall(
        r"async_create_issue\((.*?)\)\s*\n(?=\s*(?:def|#|@|\Z))", src, re.S,
    )
    assert creates, "found no create sites — the pattern stopped matching"
    offenders = [
        c[:80] for c in creates
        if re.search(r'_\{vin\}"', c) and "mask_vin" not in c
    ]
    assert not offenders, f"repair ids built from a raw VIN: {offenders}"
