# Copyright 2026 Prash Albert Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two diagnostics that described a setup the user no longer had.

@indigomejor (#1850) delivered v5.1.0 measurements and found two things. He
called both cosmetic; one of them is not, quite.

**The stand-down that never happened.** On his portal-less entry the log said

    EU Data Act portal: 3 polls with no fresh snapshot — standing down from the
    60s drop-retry to the configured 600s until one lands

while his measured cadence was 621-643 s against a 600 s interval — so nothing
ever stood down, because the drop-retry was never running. The counting block
sat *before* the gate that asks whether a portal is armed, so it counted and
spoke on entries the retry does not apply to. The number was true; the action
it described never happened.

Not purely cosmetic, which is the part worth separating: the streak also kept
climbing while the portal was off, so arming the portal later started with the
retry budget already spent and the fast retry never got its first poll.

**The label that outlived its truth.** His diagnostics kept reporting
``skoda_official: disabled by source mode (mysmob_only)`` after he had switched
mode and the channel had been armed. The cause is a missing *write*, not a
missing clear: the steady-state already-enrolled path runs on every poll and
was the only arming path that recorded no label, so whichever label was written
last stood for the life of the client.

A clear would have been the wrong instrument. #1901 deliberately put failure
labels into ``probe_outcomes`` so a probe that ran and was refused can be told
apart from one that never ran; clearing the dict at the wrong moment throws
that away. The fix is the write.
"""
from __future__ import annotations




# ── the stand-down log and the budget ──────────────────────────────────────


# ── the arming label ───────────────────────────────────────────────────────


def test_nothing_clears_the_probe_outcomes_wholesale() -> None:
    """The instrument this fix deliberately did NOT reach for.

    #1901 put failure labels in there so a refused probe is distinguishable
    from one that never ran. A blanket clear would undo that, so the only
    sweep that exists stays scoped to the ``channel:`` prefix.
    """
    import pathlib

    import custom_components.mycupra_connect as pkg

    offenders: list[str] = []
    for path in pathlib.Path(pkg.__file__).parent.rglob("*.py"):
        lines = path.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "probe_outcomes" not in stripped:
                continue
            if ".clear()" not in stripped and not stripped.endswith(
                "probe_outcomes = {}"
            ):
                continue
            # A defensive re-init is not a clear. Three sites write
            # ``self.probe_outcomes = {}`` guarded by ``if not isinstance(...)``
            # or ``if not hasattr(...)`` immediately before merging a
            # connector's outcomes up — base.py, porsche.py and vw_eu.py. The
            # first version of this check flagged all three and the failure was
            # mine, not theirs.
            window = " ".join(lines[max(0, idx - 3):idx])
            if "isinstance" in window or "hasattr" in window:
                continue
            offenders.append(f"{path.name}:{idx}")
    assert not offenders, (
        f"probe_outcomes is cleared wholesale at {offenders}; #1901's failure "
        "labels would be lost with it"
    )
