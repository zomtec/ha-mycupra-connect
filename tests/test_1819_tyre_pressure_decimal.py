# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1819 (Kolbi, Audi A6 2026) — a tyre pressure of 2.8 bar was shown as 2.

The portal sent exactly this, quoted from the report:

    {"dataFieldName": "tyre_pressure_actual_rear_right", "value": "2.8"}

and every tyre-pressure entity dropped the fraction. The cause is two lines
apart: ``_to_int`` is ``int(_to_float(raw))``, which truncates rather than
rounds, and all fifteen tyre-pressure fields were typed ``int``. Rounding would
have been just as wrong: 2.8 bar is not 3 bar. The values are a measurement
with one decimal, so they are floats now.

The reporter could not see the worse half. The TPMS classifier reads the same
raw family through the same ``_to_int`` and then asks whether any corner is
``> 1`` or ``== 1``, because the field dictionary defines 0 as unsupported and
1 as invalid for the integer unit. Truncation turns any corner between 1.0 and
2.0 bar into exactly 1, so a car with a soft tyre was classified as having an
indirect TPMS that reports no numbers at all. That is the one moment the
reading matters most, and it is also the inverse of the stated intent, which
``test_tpms_status`` spells out: "measured" when a corner reports a real > 1
reading, "indirect" when the family is present but all-"1".

Unchanged on purpose: the 0/1 sentinel set itself. For the integer unit those
are the documented unsupported and invalid markers, and a bar car reporting a
genuine 1.0 is indistinguishable from the marker in the payload, so dropping it
stays the safe reading until a car actually reports one. Publishing a sentinel
as a measurement is the #1403 mistake, and it is worse than losing one
implausibly low value.
"""
from __future__ import annotations


from custom_components.mycupra_connect.cariad.models import VehicleData

class TestItReachesTheRestOfTheIntegration:

    def test_the_fields_are_typed_as_floats(self):
        """An int annotation is what truncated them in the first place."""
        import dataclasses

        hints = {f.name: str(f.type) for f in dataclasses.fields(VehicleData)}
        wrong = [
            name
            for name, typ in hints.items()
            if name.startswith(
                ("tyre_pressure_actual_", "tyre_pressure_required_",
                 "tyre_pressure_diff_")
            )
            and "float" not in typ
        ]
        assert not wrong, wrong

    def test_all_fifteen_fields_are_covered(self):
        """Guard against fixing four corners and forgetting the spare."""
        import dataclasses

        names = [
            f.name
            for f in dataclasses.fields(VehicleData)
            if f.name.startswith(
                ("tyre_pressure_actual_", "tyre_pressure_required_",
                 "tyre_pressure_diff_")
            )
        ]
        assert len(names) == 15, names

    def test_no_sensor_descriptor_forces_whole_numbers(self):
        """A display precision of 0 would hide the fix in the UI."""
        from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

        bad = [
            desc.key
            for desc in SENSOR_DESCRIPTIONS
            if desc.key.startswith("tyre_pressure_")
            and getattr(desc, "suggested_display_precision", None) == 0
        ]
        assert not bad, bad
