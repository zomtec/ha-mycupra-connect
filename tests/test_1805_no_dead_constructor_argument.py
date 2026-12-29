# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A constructor argument that looked like brand support and was never read.

@bzykcar (#1805) asked a direct question: is there any sign-in path left that
would give an Audi a BFF token? Answering it meant reading the strategy chain,
and on the way through, ``WebsiteAuthProxyConnector`` turned out to accept a
``brand`` argument. The runtime passed the entry's **real** brand into it:

    connector = WebsiteAuthProxyConnector(
        session, self._email, self._password, brand=self._brand.name,
    )

``self._brand = brand`` was the only line that ever touched it. Nothing read it
again, anywhere. The connector is volkswagen.de in every path it has, so an
Audi entry routed through it would have reached the Volkswagen site and signed
in successfully — and anyone wiring Audi through this as a "lever" would have
watched that work and concluded the lever existed.

That is worse than having no parameter. A missing parameter is a question you
have to answer; a dead one is an answer you can believe. Both it and the dead
``self._aiohttp_session`` store beside it are gone.

The test below is deliberately not "assert there is no brand argument". That
would pin the symptom and let the next dead knob through. It pins the shape:
**an __init__ parameter copied onto self must be read somewhere in the class.**
That invariant is what the brand argument violated, and it is what would have
caught it the day it was added.

Scope note: this checks the constructors of the auth connectors, not every
class in the integration. These are the classes a brand is plumbed through, so
they are where a dead knob reads as capability. Widening it is cheap if it ever
earns its place; pretending it is already repository-wide would not be.
"""
from __future__ import annotations




# Attributes that are legitimately written and never read, with the reason.
# Every entry here is a hole in the check above, so each one has to say why it
# is not the bug this file exists to catch.
_ALLOWED_WRITE_ONLY: dict[tuple[str, str], str] = {
    # _canaries.py explains this: the marker exists so a copy of the module
    # carries provenance. Being inert is the whole point, and it is not
    # assigned from a constructor parameter, so the check below never sees it.
}


# The auth connectors a brand is plumbed through.




def test_no_caller_still_passes_a_brand() -> None:
    """Grep-level guard: a stale keyword argument would be a TypeError at
    runtime, on a path only reachable with a real login, so it would not show
    up in the suite until a user hit it."""
    import pathlib

    import custom_components.mycupra_connect as pkg

    offenders: list[str] = []
    for path in pathlib.Path(pkg.__file__).parent.rglob("*.py"):
        lines = path.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines):
            if "WebsiteAuthProxyConnector(" not in line:
                continue
            # the call's argument list: this line plus the next few, since the
            # construction is wrapped across lines at every call site.
            call = "\n".join(lines[idx:idx + 5])
            head = call.split(")", 1)[0]
            if "brand=" in head:
                offenders.append(f"{path.name}:{idx + 1}")
    assert not offenders, f"brand= still passed to the connector at {offenders}"
