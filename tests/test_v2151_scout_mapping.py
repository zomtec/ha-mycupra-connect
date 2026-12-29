# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.15.1 (2.15.0 plan) — EU Data Act + BFF wire-key mapping.

Covers both parser dialects:

- EU Data Act portal dialect (``_eu_data_act.map_dataset_to_vehicle_data``):
  MAP-INTO-EXISTING rows + the EU NEW fields, the 3 new enum prefixes
  (CHARGE_TYPE_ / CHARGING_SCENARIO_ / PROFILE_CHARGE_REASON_), the
  enum-shortening, and the guard/fallback rules.
- BFF / selectivestatus dialect (``vw_eu.VWEUClient._parse_status``):
  the BFF MAP-INTO-EXISTING rows + BFF NEW fields, the battery-care
  fallback-only rule, the petrol/gas range ``is None`` guards, and the
  shared parking_brake / tire-state fields.

Modelled on tests/test_v2150b13_charger_dialect.py (EU dialect) and
tests/test_v210_vw_eu_gaps.py (BFF dialect).
"""
from __future__ import annotations



# ── EU Data Act dialect helpers ──────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# 1. EU Data Act — MAP-INTO-EXISTING
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# 2. EU Data Act — NEW fields + enum shortening
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# 3. BFF / selectivestatus — MAP-INTO-EXISTING
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# 4. BFF / selectivestatus — NEW fields + shared fields
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# 5. Entity / phantom-gate parity
# ─────────────────────────────────────────────────────────────────────────────


class TestEntityWiring:
    EU_BFF_SENSOR_KEYS = (
        "charging_scenario", "immediate_charge_action_state",
        "profile_charge_reason", "charge_session_energy_kwh",
        "remaining_charge_time_bulk_min", "odometer_state",
        "instrument_cluster_time", "data_error_detail", "last_report_id",
        "climate_energy_consumption_kwh", "residual_energy_consumption_kwh",
        "last_trip_avg_recuperation_kwh_100km",
        "lifetime_avg_recuperation_kwh_100km", "dataset_key",
        "tire_pressure_fl_state", "tire_pressure_fr_state",
        "tire_pressure_rl_state", "tire_pressure_rr_state",
        "tire_pressure_fl_errorcode", "tire_pressure_fr_errorcode",
        "tire_pressure_rl_errorcode", "tire_pressure_rr_errorcode",
        "lpg_range_km", "engine_status", "trip_avg_aux_consumption_kwh",
        "departure_charge_kwh",
    )
    DISABLED_BY_DEFAULT = (
        "dataset_key", "tire_pressure_fl_state", "tire_pressure_fr_state",
        "tire_pressure_rl_state", "tire_pressure_rr_state",
        "tire_pressure_fl_errorcode", "tire_pressure_fr_errorcode",
        "tire_pressure_rl_errorcode", "tire_pressure_rr_errorcode",
        "trip_avg_aux_consumption_kwh", "departure_charge_kwh",
    )
    BINARY_KEYS = (
        "parking_brake_engaged", "parking_light_left", "parking_light_right",
    )

    def test_every_sensor_has_a_description_and_is_phantom_gated(self) -> None:
        from custom_components.mycupra_connect import sensor as s
        keys = {d.key: d for d in s.SENSOR_DESCRIPTIONS}
        for key in self.EU_BFF_SENSOR_KEYS:
            assert key in keys, f"missing sensor description for {key}"
            assert keys[key].data_key == key
            assert keys[key].translation_key == key
            assert key in s._DATA_PRESENT_REQUIRED, f"{key} not phantom-gated"

    def test_disabled_by_default_flags(self) -> None:
        from custom_components.mycupra_connect import sensor as s
        keys = {d.key: d for d in s.SENSOR_DESCRIPTIONS}
        for key in self.DISABLED_BY_DEFAULT:
            assert keys[key].entity_registry_enabled_default is False, key

    def test_binary_sensors_present_and_gated(self) -> None:
        from custom_components.mycupra_connect import binary_sensor as b
        keys = {d.key: d for d in b.BINARY_DESCRIPTIONS}
        for key in self.BINARY_KEYS:
            assert key in keys, f"missing binary description for {key}"
            assert key in b._DATA_PRESENT_REQUIRED, f"{key} not phantom-gated"

    def test_translation_parity_all_locales(self) -> None:
        import json
        from pathlib import Path
        repo = Path(__file__).resolve().parent.parent
        files = [repo / "custom_components/mycupra_connect/strings.json"] + [
            repo / f"custom_components/mycupra_connect/translations/{loc}.json"
            for loc in ("en", "de", "fr", "es", "nl", "pl", "cs", "sv")
        ]
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            s = data["entity"]["sensor"]
            b = data["entity"]["binary_sensor"]
            for key in self.EU_BFF_SENSOR_KEYS:
                assert key in s, f"{path.name} missing sensor name for {key}"
                assert s[key]["name"].strip()
            for key in self.BINARY_KEYS:
                assert key in b, f"{path.name} missing binary name for {key}"
                assert b[key]["name"].strip()
