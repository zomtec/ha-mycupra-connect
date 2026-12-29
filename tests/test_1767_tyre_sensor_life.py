# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1767 — the four tyre-pressure-sensor DIDs 0x4E94 to 0x4E97.

Five Audis reported the same four fields on every poll, the largest single
family in the Scout backlog:

    LL_TirePressMonit1UDS_ReadDataByIdentMeasuValue_
        Left front tire pressure sensor remaining operation time_0x4E94

They are not tyre pressure. The name says remaining operation time of the
pressure SENSOR, so the four per-wheel pressure entities are the wrong
destination and this needs its own reading.

Why nothing happened with them: the payload is base64, and ``_uds_envelope``
json-loads it and then requires a dict. ``MTIw`` decodes to ``120``, a bare
number, so the envelope parser correctly refused it, the dispatch loop only
marks a key used after a non-empty decode, and the field came back as
undiscovered on the next poll. Forever.

The measured values decide the design. One car sends 120 on all four wheels;
the other four send 255, which is the CAN "signal not available" byte that
#1403 already screens for the charge level. So:

- 255 is screened, exactly like the sentinels the pressure-delta family drops.
- The leaf is consumed anyway when it decodes, sentinel included, because
  reading a sentinel IS an interpretation. Otherwise the four cars that send
  255, the majority of reporters, would keep filing the same issue.
- The catalogue gives these four no unit and no meaning, so the value is a
  unitless diagnostic, the same treatment the per-wheel pressure and the
  pressure delta already get for being unit-ambiguous.
"""
from __future__ import annotations

import base64

from custom_components.mycupra_connect.cariad.models import VehicleData

def test_the_samples_are_what_we_think_they_are() -> None:
    """Ground the two observed payloads before anything is built on them."""
    assert base64.b64decode("MTIw") == b"120"
    assert base64.b64decode("MjU1") == b"255"


class TestItReachesDiagnostics:
    """Unitless and diagnostic, but never hidden."""

    def test_the_four_fields_exist_on_a_bare_model(self):
        d = VehicleData(vin="X")
        for slot in ("fl", "fr", "rl", "rr"):
            assert getattr(d, f"tyre_sensor_life_{slot}") is None
