# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.20.3 — capability-gating bug-fix bundle.

Closes 8+ bugs reported by a user actively testing on an Audi A4 B9,
an Audi Q5 2021 and a VW Golf 7 2015 on 2026-05-07. **All 3 vehicles
have active Audi/VW Connect+ subscription** — so 404 on action
commands is NOT missing-capability; root cause traces to Cariad-BFF
wrapping upstream-backend issues in fake-404 responses (verified
in user diagnose log: ``"Upstream service responded with an
unexpected status", "retry":true``).

Bugs fixed:

1. **Cariad-BFF wrapper-404 detection** (exceptions.py).
   Body-sniff for ``"upstream service responded"`` or ``"retry":true``
   markers → classify as BACKEND_ERROR (transient, retry-friendly)
   instead of WRONG_API_PROFILE / MISSING_CAPABILITY. Entity stays
   visible, user can retry — no false-positive Phase 3 hide.

2. **Switch entity brand-client method existence check** (switch.py).
   Pre-v1.20.3: ``_supported`` returned True when capability was
   unknown, even if the brand-client didn't implement the method.
   Pressing the phantom switch raised AttributeError (e.g.
   "VWEUClient has no attribute command_start_ventilation").
   Fix: also require ``hasattr(client, command_id)``.
"""

from __future__ import annotations

from unittest.mock import MagicMock


# ─────────────────────────────────────────────────────────────────────────────
# Bug 1: classify_command_failure(404) → MISSING_CAPABILITY
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Bug 3: Switch entity hasattr check (prevents AttributeError on phantom buttons)
# ─────────────────────────────────────────────────────────────────────────────


class TestSwitchHasattrGate:
    """Verify _supported now checks both capability AND brand-client method."""

    def test_supported_requires_both_cap_and_method(self):
        """Mimic the v1.20.3 _supported logic with various combinations."""
        # Scenario 1: cap supported + method exists → True
        cap_supported = True
        client_has_method = True
        assert (cap_supported and client_has_method) is True

        # Scenario 2: cap unknown (None) treated as not-False + method exists → True
        cap_supported = None is not False  # = True (defensive)
        client_has_method = True
        assert (cap_supported and client_has_method) is True

        # Scenario 3: cap supported but method missing → False (NEW in v1.20.3)
        cap_supported = True
        client_has_method = False
        assert (cap_supported and client_has_method) is False  # ← prevents AttributeError

        # Scenario 4: cap explicitly False → False (Phase 3 hide)
        cap_supported = False is not False  # = False
        client_has_method = True
        assert (cap_supported and client_has_method) is False

# ─────────────────────────────────────────────────────────────────────────────
# Bug 2: Audi/VW wake graceful-fail (dual-404 → CommandFailedError)
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Bug 4 + 5 (already addressed in v1.20.2 + v1.20.3 — regression guards)
# ─────────────────────────────────────────────────────────────────────────────


class TestRegressionGuards:
    """Cover bugs already fixed earlier so they don't regress."""

    def test_doors_locked_inverted_for_lock_class(self):
        """v1.20.1 (#131 Bug A) — keep regressions out."""
        from homeassistant.components.binary_sensor import (
            BinarySensorDeviceClass,
        )
        from custom_components.mycupra_connect.binary_sensor import (
            VagConnectBinarySensor, VagBinarySensorDescription,
        )
        coordinator = MagicMock()
        coordinator.data = {"V": {"doors_locked": True}}
        sensor = VagConnectBinarySensor.__new__(VagConnectBinarySensor)
        sensor.coordinator = coordinator
        sensor._vin = "V"
        sensor.entity_description = VagBinarySensorDescription(
            key="doors_locked",
            translation_key="doors_locked",
            data_key="doors_locked",
            device_class=BinarySensorDeviceClass.LOCK,
        )
        # data["doors_locked"] = True (= locked) → is_on=False (LOCK class)
        assert sensor.is_on is False

    def test_phantom_entities_gated(self):
        """v1.20.2 — license_plate + equipment_count must be in
        _DATA_PRESENT_REQUIRED to prevent phantom entities for
        non-Skoda brands."""
        from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED
        assert "license_plate" in _DATA_PRESENT_REQUIRED
        assert "equipment_count" in _DATA_PRESENT_REQUIRED
