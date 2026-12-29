# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1858 — a type-only import took the whole integration down on older HA.

``repairs.py`` imported ``RepairsFlowResult`` at module level. The name only
exists from HA 2026.9, and HA loads the repairs platform as soon as the
integration sets up, so on anything older the import raised and the whole
integration failed to set up — with a traceback naming *repairs*, which sends
people looking at their repair issues instead of at their HA version. Meanwhile
``hacs.json`` advertised ``2024.4.0``, so HACS offered the update to exactly
the installations it would break.

Every use of the name is a ``-> RepairsFlowResult`` return annotation, so it
belongs under ``TYPE_CHECKING``. That needs ``from __future__ import
annotations`` as well: HA before 2026.10 runs Python 3.13, which evaluates
annotations eagerly at function definition, so the import alone would only
trade the ImportError for a NameError. Python 3.14 defers them (PEP 649) and
would not need the future import — which is exactly why a test that only runs
on 3.14 has to check for it explicitly rather than rely on the module importing
cleanly here.
"""
from __future__ import annotations

import json
from pathlib import Path


_ROOT = Path(__file__).resolve().parent.parent


def test_hacs_declares_a_floor_that_was_measured_not_guessed() -> None:
    """The second half of #1858: the manifest has to stop promising versions
    the code does not run on.

    Two constraints are known, both verified rather than read off a changelog:

    * HA 2026.2 introduced the ALPN-bucketed ``util.ssl.client_context`` the
      volkswagen.de HTTP/2 channel now asks for by name.
    * HA 2026.6.0 is where ``RepairsFlowResult`` starts being exported —
      @thomascombe measured it absent on 2026.4.3 and 2026.5.0 and present
      after upgrading.

    The floor is the HIGHER of the two even though the TYPE_CHECKING guard
    means the code itself would run on 2026.2: nobody has audited every other
    HA API this integration touches for introduction dates, and 2026.6.0 is a
    version a real installation was seen working on. Under-declaring is how
    #1858 reached users in the first place; over-declaring only costs a few
    old installations an update offer.
    """
    cfg = json.loads((_ROOT / "hacs.json").read_text(encoding="utf-8"))
    floor = cfg["homeassistant"]
    major, minor = (int(p) for p in floor.split(".")[:2])
    assert (major, minor) >= (2026, 6), (
        f"hacs.json promises {floor}; RepairsFlowResult is only exported from "
        "2026.6.0, which is also the version the reporter measured working"
    )

    # And the lower constraint has to be true of the import we rely on.
    from homeassistant.util.ssl import SSL_ALPN_HTTP11_HTTP2, client_context

    # #1965 — compared as a set on purpose. This assertion exists to show the
    # ALPN-bucketed context we ask for by name is really there; the ORDER
    # inside the bucket is Home Assistant's protocol preference, not ours. We
    # pass the constant to ``client_context`` untouched and never read its
    # order (grep: the only uses are the import and that call). HA 2026.11
    # flipped it to ``("h2", "http/1.1")``, which prefers HTTP/2 — if anything
    # an improvement for this channel — and the old equality turned that into
    # a red test. Pinning a neighbour's preference is how a cosmetic upstream
    # change arrives looking like a breakage.
    assert set(SSL_ALPN_HTTP11_HTTP2) == {"http/1.1", "h2"}
    assert client_context is not None
