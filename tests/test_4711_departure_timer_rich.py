"""The ``set_departure_timer`` action accepts valid calls and refuses bad ones."""

from unittest.mock import MagicMock

import pytest
import voluptuous as vol


# ---------------------------------------------------------------------------
# service schema accepts / rejects
# ---------------------------------------------------------------------------

def _departure_schema() -> vol.Schema:
    """Pull the real set_departure_timer vol schema out of _register_services."""
    from custom_components.mycupra_connect import _register_services

    captured: dict = {}

    def _register(domain, name, handler, schema=None, supports_response=None):
        captured[name] = schema

    hass = MagicMock()
    hass.services.async_register = MagicMock(side_effect=_register)
    hass.services.has_service = MagicMock(return_value=False)
    _register_services(hass)
    schema = captured["set_departure_timer"]
    assert schema is not None
    return schema


class TestServiceSchema:

    def test_rejects_bad_timer_id(self):
        schema = _departure_schema()
        with pytest.raises(vol.Invalid):
            schema({
                "vin": "VIN0000000000001",
                "timer_id": 4,  # only 1..3 allowed
                "enabled": True,
            })

    def test_minimal_call_still_valid(self):
        schema = _departure_schema()
        out = schema({"vin": "V", "timer_id": 2, "enabled": False})
        assert out["timer_id"] == 2
        assert "charging" not in out
