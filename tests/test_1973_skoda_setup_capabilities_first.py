# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1973 — the Škoda setup read loads the garage document before get_status.

The first status read of a setup ran before any capability list existed, so the
battery-health capability skip could not apply and a petrol car paid a full 5xx
retry ladder on that endpoint at every start. ``_setup_initial_reads`` now
fetches the garage document first (Škoda only); the later fetches in the
background finish and in ``_enrich`` hit the 24 h cache, so no request is added.
"""
from __future__ import annotations



def test_every_follow_up_fetch_goes_through_the_cache() -> None:
    """The tests above drive a stand-in for ``_enrich``; this pins the real code.

    "No request is added overall" holds only while every later fetch (the
    background finish and ``_enrich``) calls ``refresh_capabilities`` without
    ``force``, so it lands on the 24 h cache the setup read just filled.
    """
    import pathlib
    import re

    import custom_components.mycupra_connect.coordinator as coordinator_module

    source = pathlib.Path(coordinator_module.__file__).read_text(encoding="utf-8")
    calls = re.findall(r"self\.refresh_capabilities\(([^)]*)\)", source)
    assert len(calls) >= 3, calls  # setup read, background finish, _enrich
    assert [c for c in calls if "force" in c] == []
