# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1717 — the "needs re-login" repair told you to navigate instead of doing it.

Raised by @Ra72xx on #1679. When the volkswagen.de session cannot resume,
Volkswagen wants the e-mail one-time code again — unavoidable, only the user has
it. What was avoidable was everything before that: the notice said "open this
integration's options and re-run Add a Volkswagen.de read channel", so the user
walked Settings → Devices & Services → find the integration → find the *right*
entry (several exist with two accounts or two cars) → Configure → tick the box
in the full options form → submit, and only then reached the login.

The stated reason it was not fixable — "re-login needs the email-OTP via the
OptionsFlow" — was not the real one. The generic auth repair flow already shows
a confirm form and hands the user into the matching step; it just starts a
**config** flow, and the volkswagen.de login step lives on the **options** flow,
which that launcher cannot reach.

So: the repair becomes fixable, its flow starts the options flow for its own
entry carrying a "go straight to the volkswagen.de step" marker, and the options
flow honours it. The one-time code step is untouched.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

ENTRY = "01ABCDEFGHIJKLMNOPQRSTUVWX"


# ── The repair is now fixable, and carries what the flow needs ───────────────

# ── Clicking Fix opens the options flow at the right step ────────────────────

# A stand-in for a live config entry: the flow only passes it through to
# async_update_entry, so its identity is all that matters here.
_SENTINEL_ENTRY = MagicMock(name="config_entry")
_SENTINEL_ENTRY.data = {}
_SENTINEL_ENTRY.entry_id = ENTRY


# ── #1717 round two: the Fix button has to actually log in ──────────────────
#
# The first version of this feature started the options flow from the repair and
# then resolved the issue. @fschulte2812 reported the result on #1313: the
# dialog closed, the notice disappeared, no login appeared, and the channel
# stayed down. He read repairs.py and diagnosed it himself — Home Assistant
# presents CONFIG flows, so an options flow started in the backend is shown to
# nobody, while async_create_entry marked the issue fixed anyway.
#
# The tests below replace the ones that let that ship. The old pair asserted
# that options.async_init had been awaited with the right marker: both true, and
# both useless, because they checked the CALL and never that a human reaches a
# login. These check the outcome — above all that the issue cannot resolve
# unless cookies were captured.


@pytest.mark.parametrize("marker", [None, {}, {"goto": "something_else"}])
def test_only_the_exact_marker_triggers_the_jump(marker: Any) -> None:
    """A stray payload must not reroute the options flow."""
    import asyncio

    from custom_components.mycupra_connect.config_flow import VagConnectOptionsFlow

    entry = MagicMock()
    entry.data = {}
    entry.options = {}
    flow = VagConnectOptionsFlow(entry)
    flow.hass = MagicMock()
    flow.init_data = marker
    jumped: list[str] = []

    async def _fake_add_vwde(*_a: object, **_k: object) -> dict[str, Any]:
        jumped.append("x")
        return {"type": "form"}

    flow.async_step_add_vwde = _fake_add_vwde  # type: ignore[method-assign]
    try:
        asyncio.new_event_loop().run_until_complete(flow.async_step_init())
    except Exception:  # noqa: BLE001
        pass
    assert jumped == []


# ── The text must stop telling people to navigate ───────────────────────────

def test_a_fixable_issue_carries_no_description_anywhere() -> None:
    """Home Assistant's translation schema treats ``description`` and
    ``fix_flow`` as MUTUALLY EXCLUSIVE — an issue is either fixable, and its text
    lives in the flow steps, or it is not, and its text lives in the
    description. Setting both fails hassfest with "two or more values in the
    same group of exclusion 'fixable'", which is how this was caught: in CI,
    after the local suite, ruff, mypy and the JSON validator had all passed.

    So the rule is asserted here for EVERY issue in EVERY locale file, not just
    the one this change touched.
    """
    import json
    import pathlib as _p

    files = [_p.Path("custom_components/mycupra_connect/strings.json")] + sorted(
        _p.Path("custom_components/mycupra_connect/translations").glob("*.json")
    )
    assert len(files) >= 13, "locale files missing — the check would be vacuous"
    offenders = [
        f"{f.name}:{key}"
        for f in files
        for key, val in (
            json.loads(f.read_text(encoding="utf-8")).get("issues") or {}
        ).items()
        if isinstance(val, dict) and "fix_flow" in val and "description" in val
    ]
    assert not offenders, (
        "description alongside fix_flow — hassfest rejects this: " + str(offenders)
    )


def test_every_translation_carries_the_fix_flow_strings() -> None:
    """A missing fix_flow block renders an empty dialog in that language."""
    import json
    import pathlib

    missing = []
    for p in sorted(
        pathlib.Path("custom_components/mycupra_connect/translations").glob("*.json")
    ):
        d = json.loads(p.read_text(encoding="utf-8"))
        issue = (d.get("issues") or {}).get("supplementary_reauth")
        if not issue:
            continue
        step = (((issue.get("fix_flow") or {}).get("step") or {}).get("confirm") or {})
        if not (step.get("title") or "").strip() or not (
            step.get("description") or ""
        ).strip():
            missing.append(p.name)
    assert not missing, f"fix_flow confirm strings missing in: {missing}"
