# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One unmappable field, three people asked to file it.

``eu_data_act.jobStatus`` raised the user-facing Scout repair three times — on
volkswagen (#1831, @Dirk-fs), on an ID.7 Tourer GTX (#1838) and on a CUPRA
Tavascan (#1861, @sssfamilientermine-wq). Three reporters were prompted to
hand-file the same already-known field.

Grounded before suppressing anything: the shipped catalogue has **zero** names
containing "jobstatus", "job_status" or "job space status" (control: "mileage"
matches, so the search works), nothing maps or allowlists it, and
``lookup("eu_data_act.jobStatus")`` is None under both the shipped and the
#1899 lookup. It is genuinely unmapped rather than a victim of a broken lookup.

It is **repair**-skipped and deliberately not added to the envelope-noise set,
which would drop it from ``raw_unmapped_fields`` altogether. The samples are
``JOBSTATUS_FLASHING`` and ``JOBSTATUS_DONE``, and those read two ways: a
portal export-job envelope status (plumbing) or a software-flash job actually
running on the car (a real signal worth an entity). Three samples cannot settle
that, and the two readings call for opposite actions — so stop the nagging and
keep the data, which leaves the question answerable.

Two defects turned up while doing it.

**The skip set was matched case-sensitively.** Every entry in it is lower case
and the portal spells this field ``jobStatus``, so adding it as ``jobstatus``
would have skipped nothing while the set *looked* like it covered the field.
The envelope-noise check in ``_eu_data_act.py`` already lowercases its leaf;
this one did not.

**And deleting the card threw away the user's "ignore".** ``findings`` being
empty and every finding being repair-skipped were one branch, and both deleted
the repair. HA's ``async_delete_issue`` pops the whole registry entry, and a
dismissal lives on that entry as ``dismissed_version`` — so a field that keeps
reappearing kept raising a fresh, un-ignored card at someone who had already
said no. A refresh is safe; only the delete is not. The two cases are separate
now: nothing found deletes, all-skipped leaves the card alone.
"""
from __future__ import annotations

import dataclasses
import inspect






# ── the field stops nagging, in either spelling ────────────────────────────


# ── and is not data-suppressed ─────────────────────────────────────────────


# ── nothing-found and all-skipped are not the same thing ───────────────────


# ── the premise: why deleting is the unsafe one ────────────────────────────


def test_ha_delete_drops_the_dismissal_but_a_refresh_does_not() -> None:
    """Pins the Home Assistant behaviour the fix is built on.

    Read from the installed HA rather than assumed: ``async_delete`` pops the
    registry entry, so the ``dismissed_version`` that records the user's
    "ignore" goes with it, while ``async_get_or_create`` replaces the entry
    through ``dataclasses.replace`` without naming that field — so a refresh
    keeps it. If a future HA changes either, this test fails before anyone
    wonders why the dismissal came back.
    """
    import homeassistant.helpers.issue_registry as ha_ir

    delete_src = inspect.getsource(ha_ir.IssueRegistry.async_delete)
    assert "self.issues.pop(" in delete_src, (
        "HA no longer removes the whole entry on delete; re-check whether "
        "deleting still discards the dismissal"
    )

    create_src = inspect.getsource(ha_ir.IssueRegistry.async_get_or_create)
    # Only the REPLACE branch matters. The new-entry branch sets
    # dismissed_version=None, which is correct — a brand-new issue has no
    # dismissal — and my first version of this assertion searched the whole
    # function, found that line, and declared the premise broken. Read from the
    # syntax tree rather than by slicing text, which is also how the second
    # version broke: HA's closing paren is not where I guessed.
    import ast
    import textwrap

    tree = ast.parse(textwrap.dedent(create_src))
    replace_kwargs: set[str] = set()
    entry_kwargs: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = ast.unparse(node.func)
        if name.endswith("dataclasses.replace") or name == "replace":
            replace_kwargs |= {k.arg for k in node.keywords if k.arg}
        elif name == "IssueEntry":
            entry_kwargs |= {k.arg for k in node.keywords if k.arg}

    assert replace_kwargs, "no dataclasses.replace call found in get_or_create"
    assert "dismissed_version" not in replace_kwargs, (
        "HA's get_or_create now rewrites dismissed_version when refreshing an "
        "existing issue; a refresh may no longer preserve the user's ignore"
    )
    # ...and the new-entry branch does zero it, which is exactly why
    # delete-then-recreate loses the dismissal while a plain refresh does not.
    assert "dismissed_version" in entry_kwargs
    # and the field really is where the dismissal lives
    assert "dismissed_version" in {
        fld.name for fld in dataclasses.fields(ha_ir.IssueEntry)
    }
    assert "dismissed_version" in inspect.getsource(ha_ir.IssueRegistry.async_ignore)
