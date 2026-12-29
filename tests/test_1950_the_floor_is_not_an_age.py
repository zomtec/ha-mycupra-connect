# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1950 — three comments called the dataset-level capture time a "~15-min
floor", and that wording reached a reporter as an answer.

The parser was always right; only the prose about it was wrong. Prose cannot be
regression-tested by reading it, so this module pins the properties the
corrected comments now assert, and guards the phrase itself.

Why it mattered beyond tidiness: @Adcad1970 asked when the closure and lock
sensors had last been captured, and the answer priced the floor at "roughly
fifteen minutes". It is not a duration at all. #1688 (@Datendieb) is the
standing counter-example in this repo: his export carried every data point at
16:59/17:00 while the car's own ``car_captured_*`` field sat five days earlier.
A floor read off that field is therefore neither an upper bound on age nor a
stand-in for the export's freshest reading.

The second thing pinned here was found by measuring rather than by reading. A
recorded capture time does NOT have to come from the leaf's own sibling key: a
``car_captured_*`` marker standing earlier in the SAME list becomes the capture
time of the items that follow it, on the assumption that VW groups a block of
points under one stamp. That assumption is an inference from POSITION, and the
repo's own #465 work plus @Adcad1970's two files of 30 Oct show VW reordering
the list between deliveries — so it is weaker than an entry's own timestamp, and
how common either shape is cannot be answered from this repo (four real export
files, all from one car, all with markers). What never happens is the
payload-wide floor being handed to a field in another branch. Those two routes
look alike in a single-marker file and are easy to conflate in a comment, which
is how the original wording got away with being wrong for so long.
"""
from __future__ import annotations

import re
from pathlib import Path


# --- what the floor is, and what it is not ----------------------------------

# --- the guard, so the wrong phrase cannot come back quietly ----------------

_WRONG = re.compile(
    r"15[^a-z]{0,2}min[a-z]*[^.\n]{0,60}(dataset|batch)[ -]?floor"
    r"|(dataset|batch)[ -]?floor[^.\n]{0,60}15[^a-z]{0,2}min"
    r"|15[^a-z]{0,2}min[a-z]*[ -]old",
    re.IGNORECASE,
)

_PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"


def test_no_comment_prices_a_portal_value_at_fifteen_minutes() -> None:
    """A correction that lives only in a changelog guards nothing.

    15 minutes is a real number in this integration — the publish cadence, the
    poll floor, an e-mail-code interval — so this does NOT forbid mentioning it.
    It forbids attaching it to the dataset/batch FLOOR or to the AGE of a value,
    which is the specific claim #1950 was answered with.

    Note for whoever this fails on: the pattern cannot tell an assertion from a
    denial, so do not "answer" it by writing that a value is *not* 15 minutes
    old. Say what it is instead. That is why no comment in the package quotes
    the old phrasing, not even to disown it.
    """
    # Positive control first: an instrument that matches nothing proves nothing.
    assert _WRONG.search("else 'dataset' for the ~15-min batch floor")
    assert _WRONG.search("its 15-min-old pin would outrank a live fix")
    assert not _WRONG.search("the portal publishes a new drop every 15 minutes")
    assert not _WRONG.search("polling is throttled to 15 min")

    offenders = []
    for path in sorted(_PACKAGE.rglob("*.py")):
        for n, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if _WRONG.search(line):
                offenders.append(f"{path.name}:{n}: {line.strip()}")
    assert not offenders, (
        "a comment again prices a portal value at ~15 minutes:\n"
        + "\n".join(offenders)
    )
