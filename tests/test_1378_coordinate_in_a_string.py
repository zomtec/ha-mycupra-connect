# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1378 — the Vehicle Data Scout posted a reporter's parked position.

MEB portal cars ship the vehicle position in the continuous EU Data Act feed as
the STRING ``persLocation`` = ``"[<lat>, <lon>]"``, six decimals (~0.1 m). Every
Scout issue carries a footer promising its readers "GPS rounded to 1 decimal",
and ``mask_value`` did round — but only a ``float``. Every string form went out
at full precision, so the coordinates had to be hand-redacted in the issue body
and the original revision deleted.

Measured on the unfixed masker: of nine shapes a coordinate can arrive in, six
survived with full precision, and every one of those six was a string. The VIN
in a hex blob, two fixes earlier in the same module, leaked five times before
anyone fixed the masker. This is that defect in a second data type.

Every coordinate in this file is invented. The reporter's own value is not in
this repository and must not come back into it — not as a fixture, not as an
example, not in a docstring.
"""
from __future__ import annotations

import json
import re



# Anything still carrying two or more decimals was not rounded to one.
PRECISE = re.compile(r"\d{1,3}\.\d{2,}")

# The shape the portal actually sends, with invented digits.
OBSERVED = "[50.123456, 4.654321]"


def test_the_diagnostics_export_cannot_carry_the_pair_either() -> None:
    """The second surface, and the one a reporter attaches to a public issue.

    ``_GPS_KEYS`` in ``diagnostics`` is keyed on the field NAME, and
    ``persLocation`` is in neither set, so it fell through to the string branch
    — which masked e-mails and ``?latitude=`` URLs but not a bracketed pair.
    Both surfaces now share one rule; this test is what keeps the second one
    from being forgotten when the first is changed.
    """
    from custom_components.mycupra_connect.diagnostics import _scrub

    payload = {
        "raw_unmapped_fields": {
            "eu_data_act.persLocation": OBSERVED,
            "persLocation": OBSERVED,
            "latitude": 50.123456,
        }
    }

    # Default: privacy-by-default is removal, not rounding.
    default = _scrub(payload, gps_round=False)["raw_unmapped_fields"]
    assert not PRECISE.search(json.dumps(default)), default
    assert default["latitude"] == "**REDACTED**"          # positive control
    assert default["persLocation"] == "[REDACTED, REDACTED]"
    assert default["eu_data_act.persLocation"] == "[REDACTED, REDACTED]"

    # Opt-in: one decimal, as the neighbouring query-string rule does.
    opted = _scrub(payload, gps_round=True)["raw_unmapped_fields"]
    assert not PRECISE.search(json.dumps(opted)), opted
    assert opted["latitude"] == 50.1                      # positive control
    assert opted["persLocation"] == "[50.1, 4.7]"
