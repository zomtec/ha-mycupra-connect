# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for v1.17.1 — Bruno Quick-Wins Bundle.

Six feature groups (all SEAT/CUPRA OLA additions from
``Timwun/Cupra-WeConnect-Bruno-Collection`` deep-dive):

A) ``_post_with_ab_fallback`` generic helper — primary URL on 404
   falls back to legacy URL with body action.
B) Window heating endpoint A/B fix — Bruno path first
   ``/vehicles/{vin}/windowheating/requests/{action}``, fallback to
   legacy ``/v2/vehicles/{vin}/climatisation`` body action.
C) Ventilation start/stop — new endpoint, no body, no fallback.
D) Aux heating start/stop with SecToken (start) — A/B URL fallback
   between Bruno-path and pycupra-path.
E) Battery Care GET endpoints + coordinator refresh + brand-restriction.
F) Capabilities path A/B fallback — try plural first, fall back to
   Bruno's singular path with userId.
G) Charging actions A/B fallback — try newer non-/v1 path first,
   fall back to legacy /v1/.../actions.
H) #36 Navigation — PUT /v1/users/vehicles/{vin}/destination with
   verbatim Bruno body shape (single-element JSON array).
I) Capability-Map entries for new commands.
J) _COMMAND_CLASS registrations.
"""

from __future__ import annotations




# ─────────────────────────────────────────────────────────────────────────────
# A) _post_with_ab_fallback generic helper
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# B) Window heating A/B fix
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# C) Ventilation
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# D) Aux heating with SecToken + A/B fallback
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# E) Battery Care GET + coordinator refresh
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# F) Capabilities path A/B fallback
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# G) Charging actions A/B fallback
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# H) #36 Navigation
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# I) Capability-Map entries for new commands
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# J) _COMMAND_CLASS registrations
# ─────────────────────────────────────────────────────────────────────────────


class TestCommandClassRegistry:
    def test_ventilation_class(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        cmd = VagConnectCoordinator._COMMAND_CLASS
        assert cmd["command_start_ventilation"] == "ventilation"
        assert cmd["command_stop_ventilation"] == "ventilation"

    def test_aux_heating_class(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        cmd = VagConnectCoordinator._COMMAND_CLASS
        assert cmd["command_start_aux_heating"] == "aux_heating"
        assert cmd["command_stop_aux_heating"] == "aux_heating"

    def test_destination_class(self):
        from custom_components.mycupra_connect.coordinator import VagConnectCoordinator
        cmd = VagConnectCoordinator._COMMAND_CLASS
        assert cmd["command_send_destination"] == "destination"
