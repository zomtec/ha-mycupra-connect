# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""We Connect app 4.8.1 read fields: ``safelockActive`` and ``chargePowerLimitationReason``.

The shapes come from the decompiled app (AccessStatus gained a required
``safelockActive`` Boolean, BatteryStatus an optional ``chargePowerLimitationReason``
string-wrapper enum). No car has been seen sending either. The vocabulary of the
reason is unknown, so the token is surfaced raw and never mapped or dropped.
"""
from __future__ import annotations



from custom_components.mycupra_connect.binary_sensor import (
    _DATA_PRESENT_REQUIRED as BIN_REQUIRED,
    BINARY_DESCRIPTIONS,
)
from custom_components.mycupra_connect.sensor import (
    _DATA_PRESENT_REQUIRED as SENSOR_REQUIRED,
    SENSOR_DESCRIPTIONS,
)


def test_entities_are_wired_and_phantom_gated() -> None:
    b = next(x for x in BINARY_DESCRIPTIONS if x.key == "safelock_active")
    assert b.data_key == "safelock_active"
    assert "safelock_active" in BIN_REQUIRED
    s = next(x for x in SENSOR_DESCRIPTIONS if x.key == "charge_power_limitation_reason")
    assert s.data_key == "charge_power_limitation_reason"
    assert "charge_power_limitation_reason" in SENSOR_REQUIRED
