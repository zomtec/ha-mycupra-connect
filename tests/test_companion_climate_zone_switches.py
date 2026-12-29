"""The climate zone switches are controls of the climate sheet."""

from __future__ import annotations

import pytest

from custom_components.mycupra_connect import switch as switch_mod


@pytest.mark.parametrize(
    "key", ["climate_zone_front_left_switch", "climate_zone_front_right_switch"]
)
def test_zone_switches_are_controls(key):
    assert key in switch_mod._COMPANION_CLIMATE_CONTROL_KEYS
