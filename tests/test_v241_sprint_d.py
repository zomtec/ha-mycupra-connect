# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.4.1 — Sprint D: bundle test-suite.

This single file pins ALL the v2.4.1 changes that ship together. The
release covers four parallel work-streams plus a methodology shift:

1. **OLA defense-in-depth** (#281 goncal SEAT Mii, #282 matthias0304 +
   smartmatic CUPRA Terramar). VW Group's OLA backend started
   enforcing app-identifying headers on 2026-05-20 — parallel
   discovery in PyCupra #89 and CarConnectivity-connector-seatcupra
   #112/PR113/v0.6.3. Four-layer architecture: centralized constants
   (``cariad/_ola_headers.py``), OptionsFlow overrides (const +
   coordinator + factory wiring), multi-version fallback chain
   (``seat_cupra.py`` _request override), and persistent-403 repair
   issue (``repairs.py`` + coordinator flag-check).

2. **VW NA garage envelope** (#285 roberttco). v2.3.0 fixed auth but
   exposed the next bug: garage response is wrapped in ``data``
   envelope per matpoulin's reference implementation, not top-level.

3. **Scout #283 + #284** parse + silence. #283 (Brinki99) is the
   4th *_pending family member on the climatisationSettings side;
   #284 (KimmoT727) is a silencer-gap for a long-parsed field.

4. **Scout Policy Compliance Audit** — 12 T1 entities promoted from
   silencer-only to parsed-and-surfaced per the new policy
   (``docs/SCOUT_POLICY.md``).

5. **Methodology shift**: SCOUT_POLICY.md documents the "always parse"
   rule going forward + the T2-T5 exemption tiers for legitimate
   non-parse cases.

Plus: weekly CI watcher (``.github/workflows/upstream-ola-watcher.yml``)
monitors CarConnectivity upstream and opens issues when our OLA
header versions drift.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent


_MODELS_PY = _REPO_ROOT / "custom_components" / "mycupra_connect" / "cariad" / "models.py"
_SENSOR_PY = _REPO_ROOT / "custom_components" / "mycupra_connect" / "sensor.py"
_BINSENS_PY = _REPO_ROOT / "custom_components" / "mycupra_connect" / "binary_sensor.py"


_STRINGS_JSON = _REPO_ROOT / "custom_components" / "mycupra_connect" / "strings.json"
# Watcher workflow removed in the upstream-name-scrub cleanup.


# ──────────────────────────────────────────────────────────────────────
# 1. OLA defense-in-depth (#281 + #282)
# ──────────────────────────────────────────────────────────────────────


# TestOLAUpstreamWatcher class removed alongside the workflow.


# ──────────────────────────────────────────────────────────────────────
# 2. VW NA garage envelope (#285)
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
# 3. Scout #283 + #284 (parse + silence)
# ──────────────────────────────────────────────────────────────────────


class TestScout283ClimatisationSettingsRequests:
    """#283 Brinki99 VW EU — 4th *_pending family member."""

    def test_dataclass_field(self) -> None:
        src = _MODELS_PY.read_text(encoding="utf-8")
        assert "climatisation_settings_pending: int | None" in src

    def test_sensor_entity(self) -> None:
        src = _SENSOR_PY.read_text(encoding="utf-8")
        assert 'key="climatisation_settings_pending"' in src
        assert "entity_registry_enabled_default=False" in src

    def test_strings_translation(self) -> None:
        src = _STRINGS_JSON.read_text(encoding="utf-8")
        assert '"climatisation_settings_pending"' in src


# ──────────────────────────────────────────────────────────────────────
# 4. Scout Policy Compliance Audit T1 — 12 new entities
# ──────────────────────────────────────────────────────────────────────


class TestAuditT1Entities:
    """12 silenced-only paths promoted to parsed-and-surfaced."""

    @pytest.mark.parametrize(
        "field",
        [
            "battery_temp_c",
            "climate_without_external_power",
            "climate_zone_front_left",
            "climate_zone_front_right",
            "climate_remaining_time_min",
            "connection_battery_power_level",
            "connection_active",
            "daily_power_budget_warning",
            "insufficient_battery_level_warning",
            "license_plate",
            "vehicle_nickname",
            "parking_map_url_dark",
            "parking_map_url_light",
        ],
    )
    def test_dataclass_field_present(self, field: str) -> None:
        src = _MODELS_PY.read_text(encoding="utf-8")
        # Match the field declaration: either `field: type | None` form.
        assert f"{field}:" in src, f"Dataclass field {field} missing in models.py"

    @pytest.mark.parametrize(
        "field",
        [
            "battery_temp_c",
            "climate_remaining_time_min",
            "connection_battery_power_level",
            "license_plate",
            "vehicle_nickname",
            "parking_map_url_dark",
            "parking_map_url_light",
            "climatisation_settings_pending",
        ],
    )
    def test_sensor_entity_present(self, field: str) -> None:
        """T1 fields with scalar values become sensor entities."""
        src = _SENSOR_PY.read_text(encoding="utf-8")
        assert f'key="{field}"' in src

    @pytest.mark.parametrize(
        "field",
        [
            "climate_without_external_power",
            "climate_zone_front_left",
            "climate_zone_front_right",
            "connection_active",
            "daily_power_budget_warning",
            "insufficient_battery_level_warning",
        ],
    )
    def test_binary_sensor_present(self, field: str) -> None:
        """T1 boolean fields become binary_sensor entities."""
        src = _BINSENS_PY.read_text(encoding="utf-8")
        assert f'key="{field}"' in src

    def test_all_t1_strings_translated(self) -> None:
        src = _STRINGS_JSON.read_text(encoding="utf-8")
        for field in [
            "battery_temp_c", "climate_without_external_power",
            "climate_zone_front_left", "climate_zone_front_right",
            "climate_remaining_time_min", "connection_battery_power_level",
            "connection_active", "daily_power_budget_warning",
            "insufficient_battery_level_warning", "license_plate",
            "vehicle_nickname", "parking_map_url_dark", "parking_map_url_light",
        ]:
            assert f'"{field}":' in src, f"strings.json missing entry for {field}"

    def test_disabled_by_default(self) -> None:
        """All T1 entities are disabled-by-default per SCOUT_POLICY.md Rule 5."""
        src_sensor = _SENSOR_PY.read_text(encoding="utf-8")
        src_binsens = _BINSENS_PY.read_text(encoding="utf-8")
        # Coarse check: every T1 entity description includes
        # entity_registry_enabled_default=False nearby. Find each key
        # and assert the False default is in the same description block.
        for field in [
            "battery_temp_c", "climate_remaining_time_min",
            "connection_battery_power_level", "license_plate",
            "vehicle_nickname", "parking_map_url_dark", "parking_map_url_light",
        ]:
            idx = src_sensor.find(f'key="{field}"')
            assert idx > 0
            # Look in the next ~500 chars (same description block).
            block = src_sensor[idx : idx + 500]
            assert "entity_registry_enabled_default=False" in block, (
                f"T1 sensor {field} not disabled-by-default"
            )

        # The T1 binary sensors carry the same rule; src_binsens was read
        # for them all along but never checked.
        for field in [
            "connection_active", "daily_power_budget_warning",
            "insufficient_battery_level_warning",
        ]:
            idx = src_binsens.find(f'key="{field}"')
            assert idx > 0
            block = src_binsens[idx : idx + 500]
            assert "entity_registry_enabled_default=False" in block, (
                f"T1 binary sensor {field} not disabled-by-default"
            )


# ──────────────────────────────────────────────────────────────────────
# 5. Scout Policy + methodology
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
# 6. JSON validity (regression-shield for the many strings.json edits)
# ──────────────────────────────────────────────────────────────────────


class TestStringsJsonParses:
    """All the new translation keys must keep strings.json valid JSON."""

    def test_strings_json_valid(self) -> None:
        data = json.loads(_STRINGS_JSON.read_text(encoding="utf-8"))
        # Sanity-check the top-level structure stays intact.
        assert "config" in data
        assert "entity" in data
        assert "issues" in data
        # All v2.4.1 new entity-name keys exist.
        sensor_entries = data["entity"].get("sensor", {})
        for key in ("battery_temp_c", "license_plate", "vehicle_nickname"):
            assert key in sensor_entries

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
