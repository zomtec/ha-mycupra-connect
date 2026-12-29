# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A changelog promised a cleanup that the code never performed.

A repair's ``issue_id`` lands verbatim in Home Assistant's own config-entry
diagnostics, which this integration's VIN redaction never sees — the code says
so itself in ``repairs.py``. #1768 stopped new ``historical_timeout`` cards
being created with a raw VIN, and the v4.12.0 changelog told users that "any
card created before this update is cleared on upgrade so nothing lingers".

**It did not clear them.** The legacy delete lives inside
``raise_issue_historical_timeout`` and ``clear_issue_historical_timeout``, so
it only runs when that same repair is next raised or cleared:

* the raise path builds its work list from ``state == "pending"`` only and
  returns early when that list is empty, so a VIN parked in ``timed_out`` is
  never in it;
* the clear path has exactly one caller — a manual user off-switch.

So for the state the card exists *in*, neither ever fires. A card raised before
the upgrade survives it indefinitely.

**Measured, not inferred.** A user running v5.1.1 — two releases past the fix —
attached a diagnostics file to a public issue that still carried the full
17-character VIN in that id.

**#923 (@skornehl) — the scope was wrong, and this file used to pin the wrong
reason.** It asserted that sweeping the ``stale_data`` sibling (#1626) would be
dead code, because that card's clear runs inside ``_enrich`` on every poll and
so heals itself on the first poll after an upgrade. True — *while the car still
polls.* He runs two vehicles, one sold and disabled. Its card was raised on
2026-09-14 carrying the raw VIN, the vehicle never polls again, ``_enrich``
never runs for it, and two releases later the full VIN was still in that id. He
stripped it out by hand before attaching his diagnostics to a public issue.

Two further holes the same report exposed, both of them in the *shape* of the
fix rather than in its intent:

* the sweep took a list of VINs, and a sold car is in no list this code can
  build — it is not in ``self.vehicles`` at all;
* the call sat inside the cache-restore branch, so an entry with no cached
  snapshot never swept anything.

So the sweep now walks the integration's own issue registry and deletes any id
ending in something VIN-shaped, and it runs on every setup. The tests below pin
both, and the old scope assertion is inverted rather than deleted, so the
history of the decision stays readable.
"""
from __future__ import annotations

from unittest.mock import MagicMock


from custom_components.mycupra_connect.const import DOMAIN

_VIN = "WVWZZZAUZFW000000"


# ── the sweep itself ───────────────────────────────────────────────────────


# ── it has to actually run ─────────────────────────────────────────────────


# ── the scope decision, pinned rather than remembered ──────────────────────


# ── the dismissed card, measured on a real registry ───────────────────────
#
# #923 (@skornehl, 2026-10-30) — he measured the sweep on 5.2.0 and reported
# that it removed the legacy card of his sold vehicle, adding: "I had dismissed
# it in the UI, so dismissed cards are covered too."
#
# That works, and it works for a reason outside this repository: dismissing an
# issue in Home Assistant does not remove it. ``IssueRegistry.async_ignore``
# writes the entry back with ``dismissed_version`` set and fires an *update*,
# while the delete path pops the key and fires a *remove*. So the scan still
# sees a dismissed card and deletes it.
#
# The stub registry above cannot pin this: the sweep never looks at an entry's
# VALUE, only at its key, so a stub test would pass whatever the dismissed
# state was and would prove nothing. The assumption that needs guarding is Home
# Assistant's, so these two tests use a REAL ``IssueRegistry`` and will fail if
# an upgrade ever starts removing dismissed issues instead of marking them.


def _real_registry_with_legacy_card(issue_id: str):
    """A real ``IssueRegistry`` carrying one legacy raw-VIN card."""
    from homeassistant.helpers import issue_registry as ha_ir

    registry = ha_ir.IssueRegistry(MagicMock())
    # Persistence is not what these two tests are about, and a mocked hass has
    # no real clock for the debounced store to compare deadlines against.
    registry.async_schedule_save = MagicMock()  # type: ignore[method-assign]
    registry.async_get_or_create(
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=False,
        severity=ha_ir.IssueSeverity.WARNING,
        translation_key="stale_data",
    )
    return registry, ha_ir


def test_dismissing_a_card_keeps_it_in_the_registry() -> None:
    """The Home-Assistant-side assumption the sweep rests on, pinned against
    the installed package rather than assumed."""
    issue_id = f"entry1_stale_data_{_VIN}"
    registry, _ = _real_registry_with_legacy_card(issue_id)
    key = (DOMAIN, issue_id)
    assert key in registry.issues

    entry = registry.async_ignore(DOMAIN, issue_id, True)
    assert key in registry.issues, (
        "Home Assistant now removes a dismissed issue instead of marking it; "
        "the registry scan in sweep_legacy_raw_vin_issues can no longer reach "
        "a card the user dismissed, and #923 is open again"
    )
    assert entry.dismissed_version is not None

    # Control: the delete path really does remove the key, so the assertion
    # above is testing a difference and not a tautology.
    registry.async_delete(DOMAIN, issue_id)
    assert key not in registry.issues
