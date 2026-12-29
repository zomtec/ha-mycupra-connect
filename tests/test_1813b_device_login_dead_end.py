# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1813 follow-up — the expired-sign-in notice sends an Audi into a dead end.

#1813 gave a passwordless entry its own error instead of the credential
catch-all, and that part was right. What it got wrong is the sentence it then
shows, which says to choose Reauthenticate and scan the sign-in code again.

@ratclma did exactly that and reported back: the reauth went straight to the
``device_grant_retired`` banner, the same wall he had already hit six times. He
was right and the advice was wrong, so this is the correction.

Only five ``(brand, strategy)`` pairs can reach the notice at all. The raise gate
(``cariad/api/base.py``) needs ``not self._password`` and a strategy of
``device_grant``, ``device_grant_portal`` or ``mbb``, and only two config-flow
sites ever write ``dag_initial_tokens``: the device-grant one, whose brand is
constrained to ``DAG_ENABLED_BRANDS``, and the MBB one, whose brand is pinned to
Volkswagen. Of those five, exactly one is a dead end:

- ``audi`` + ``device_grant`` — DEAD. ``async_step_reauth_qr`` sets
  ``_dag_mbb = (strategy == "mbb")``, so an Audi takes the non-MBB branch and
  the retired app client, ``/device_authorization`` answers 403, and the flow
  drops back to the brand picker showing ``device_grant_retired``. Both users on
  the issue are this pair.
- ``seat`` / ``cupra`` / ``audi_na`` + ``device_grant`` — live clients.
- ``volkswagen`` + ``mbb`` — the durable e-Remote client, which also has an
  ``unauthorized_client`` failover to a backup client.

``audi`` + ``mbb`` looks like a way out and is not: Audi IS in
``MBB_DAG_BRANDS``, but both Audi MBB paths write their tokens onto an entry
that already has a password, so the gate's ``not self._password`` can never
fire for them. There is no in-place QR route for this user, which is why the
copy has to point somewhere else entirely.

Where it points: Reconfigure takes email and password and merges them onto the
existing entry (``merged = {**entry.data, **base}``), so the entry and its
history survive. That is also what the ``device_grant_retired`` banner itself
tells Audi users to do, so the two now agree.

Two further defects in the same notice, both found while grounding the above:

- The title renders "Sign in again to restore **VW Group**" and never names the
  brand, because the setup-path call omits ``brand=`` while the coordinator-path
  call passes it.
- There is no Repair button at all: the reason is absent from
  ``_FIXABLE_REASONS``, so a notice whose text says "choose Reauthenticate"
  offers nothing to click. Both reasons get a button here.

Where that button leads changed after this file was written, and the reasoning is
in ``test_1813c_reauth_routes_past_dead_grant.py``. In short: Home Assistant opens
the reauth flow itself on a ``ConfigEntryAuthFailed``, so pointing the repair
somewhere else left the dead end reachable without the user clicking anything;
and reconfigure, the first destination chosen here, does a clean rebuild of
``entry.data`` on exactly these entries. So both reasons open reauth now, and the
routing gate inside it tells them apart.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"


_TRANSLATIONS = sorted((_ROOT / "translations").glob("*.json"))

_DEAD = "device_login_grant_retired"


class TestTheCopy:
    """What the two notices may and may not say."""

    @pytest.mark.parametrize("path", _TRANSLATIONS, ids=lambda p: p.stem)
    def test_no_translation_tells_a_dead_end_user_to_scan_a_code(self, path):
        """The defect this whole change exists to remove, checked in every
        language rather than only in English."""
        data = json.loads(path.read_text(encoding="utf-8"))
        desc = data.get("issues", {}).get(_DEAD, {}).get("description", "")
        for word in ("scan", "scanne", "skann", "escane", "scansion"):
            assert word not in desc.lower(), f"{path.stem} still says {word!r}"
