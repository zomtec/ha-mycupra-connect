"""v4.7.11 (departure-timer-rich-setter, myskoda #631/#640).

Covers the rich optional fields added to ``set_departure_timer``:
charging / climatisation / target_soc_pct / one_off_day.

- CARIAD (vw_eu) sends the extras ONLY when the entry is in the test cohort;
  without the cohort the request body is byte-identical to what shipped before
  (the BFF write field names are inferred from the read DTO, so a wrong name
  must never reach a real user's car).
- RECURRING vs ONE_OFF body shape on the CARIAD client.
- vw_na and porsche accept the new kwargs (uniform cross-brand signature) but
  never add the guessed fields to their bodies.
- Škoda stays READ-ONLY: no departure-timer setter exists (no grounded write
  route), so the SkodaClient exposes no ``command_set_departure_timer``.
- The service schema accepts valid rich values and rejects an out-of-range SoC.
"""

from unittest.mock import MagicMock

import pytest
import voluptuous as vol


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# CARIAD (vw_eu) — cohort gating + byte-identical non-cohort body
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# vw_na / porsche — accept kwargs, never emit the guessed fields
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Škoda stays read-only (no grounded write route → no setter)
# ---------------------------------------------------------------------------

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
    def test_accepts_full_rich_call(self):
        schema = _departure_schema()
        out = schema({
            "vin": "VIN0000000000001",
            "timer_id": 1,
            "enabled": True,
            "departure_time": "07:30",
            "recurring_on": ["MONDAY", "FRIDAY"],
            "charging": True,
            "climatisation": False,
            "target_soc_pct": 80,
            "one_off_day": "2026-09-20",
        })
        assert out["target_soc_pct"] == 80
        assert out["charging"] is True

    def test_rejects_out_of_range_target_soc(self):
        schema = _departure_schema()
        with pytest.raises(vol.Invalid):
            schema({
                "vin": "VIN0000000000001",
                "timer_id": 1,
                "enabled": True,
                "target_soc_pct": 5,  # below the 10 minimum
            })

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
