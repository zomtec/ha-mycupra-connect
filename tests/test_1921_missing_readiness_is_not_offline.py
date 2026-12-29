# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reading that never arrived, reported as a definite "offline".

@Mex-ai11's Audi A6 (#1851) reported `connection state: online` and
`vehicle status: OFFLINE` at the same moment, on an entry whose feed had been
frozen since 12 October. The OFFLINE was not a measurement. It was manufactured
from a field that did not come.

``v()`` returns ``None`` when a path is absent, and the Volkswagen EU
connector — which serves Audi too — wrote ``… is True``, so ``None`` collapsed
to ``False``. On a feed that has stopped, the readiness field stops arriving
with everything else, so the integration confidently reported the car offline
while the official app showed it online. That contradiction is what sent him
to re-authenticate and rebuild his entry, twice, for nothing.

The contract is written into the dataclass itself (``cariad/models.py``):

    # Parser miss must NOT default to "vehicle parked + offline".
    # Conditional automations like "wake car when leaving driveway" relied
    # on ``is_online`` being honest about its uncertainty.

``vw_na``, ``skoda`` and ``seat_cupra`` all check the type before assigning.
This one did not — and ``tests/test_cariad.py`` asserted the wrong behaviour,
holding it in place.

**Downstream was already right**, which is what makes the fix safe rather than
a ripple: ``coordinator.py`` treats the field as tri-state and reads only an
explicit ``False`` as OFFLINE (#923). The connector was the only liar.
"""
from __future__ import annotations

import inspect


from custom_components.mycupra_connect.cariad import models


# ── the contract ───────────────────────────────────────────────────────────


def test_the_field_is_allowed_to_be_unknown() -> None:
    """If this ever becomes a plain ``bool`` the whole question changes, and
    the fix below would be silently undone by the type."""
    hints = models.VehicleData.__annotations__
    assert "None" in str(hints["is_online"]), (
        f"is_online is no longer tri-state: {hints['is_online']}"
    )
    assert models.VehicleData(vin="WVWZZZAUZFW000000").is_online is None, "the default is no longer unknown"


def test_the_contract_is_still_written_down() -> None:
    """The comment is the reason the other connectors guard. If it goes, the
    next person has only four implementations and no statement of intent.

    Scoped to the comment block above this field. The first version asserted
    the sentence appeared anywhere in ``models.py``, and the phrase "must NOT
    default to" occurs three times in that file — for charging and for climate
    as well — so deleting the one that governs ``is_online`` left the test
    passing on the other two. The mutation check is what said so.
    """
    src = inspect.getsource(models)
    field = src.index("is_online: bool | None")
    window = src[max(0, field - 420):field]
    assert "must NOT default to" in window, (
        "the comment above is_online no longer states that a parser miss must "
        "not default to offline; that sentence is why three connectors check "
        f"first. Window was: {window[-300:]!r}"
    )
    assert "vehicle parked + offline" in window


# ── the fix, where it was wrong ────────────────────────────────────────────


# ── the other three, so this stays a fixed inconsistency ───────────────────
