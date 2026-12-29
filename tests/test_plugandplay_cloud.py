# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for the DataPlug / plug&play cloud reader (api/plugandplay.py).

Covers the parts that are validated + deterministic: VIN → model-year decode, the
acpp snapshot → VehicleData mapping, the "VIN not enrolled" 404 → APIError, and the
tester-gated VW (wcg) login guard. No network — the HTTP layer (`_get`) is stubbed.
Synthetic VINs only (never a real one).
"""
from __future__ import annotations




# ── get_vehicles — grounded GET /vehicles (no per-user garage resource) ───────

# ── get_status: 12V battery + last-parking GPS ───────────────────────────────

# ── integration wiring: factory + brand registration ─────────────────────────

# ── driverlogs (trip logbook) — precise odometer + last-trip stats + freshness ──

# ── history paging — acpp serves oldest-first; the newest trips sit on the LAST page ──

# ── Datenstand, average speed, consumption ──

# ── polldata — per-trip time series of the newest trip ──

# ── announced end of the plug&play service (market configuration) ──

def test_service_end_sensor_is_a_phantom_gated_date():
    from homeassistant.components.sensor import SensorDeviceClass

    from custom_components.mycupra_connect import sensor as s

    desc = next(d for d in s.SENSOR_DESCRIPTIONS if d.key == "cloud_service_end_date")
    assert desc.device_class == SensorDeviceClass.DATE
    assert desc.entity_category is None              # visible, not tucked into diagnostics
    assert "cloud_service_end_date" in s._DATA_PRESENT_REQUIRED
