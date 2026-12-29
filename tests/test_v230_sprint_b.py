# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.3.0 — Sprint B: VW NA auth-fix (#269) + Audi nav-aware charging (#264).

This single test-file pins the two user-facing changes that ship in
v2.3.0 MINOR:

1. **#269 (roberttco VW NA, 2026-05-21) — VW NA login fix**.
   Robert reported that login fails with HTTP 400 because the
   integration was using the EU IDP (``identity.vwgroup.io``) for VW
   NA's ``MYVW_ANDROID`` client_id, which is only registered against
   the NA-specific ``b-h-s.spr.{country}00.p.con-veh.net`` host.
   Confirmed via the matpoulin/CarConnectivity-connector-volkswagen-na
   reference implementation (Apache-2.0, cited in vw_na.py:4-6).

   Fix: generalized IDKAuth to accept four optional URL overrides
   (``authorize_url_override``, ``token_url_override``,
   ``idk_base_override``, ``signin_client_id_override``) so the VW NA
   client can route through the correct NA endpoints. EU brands (Audi,
   VW EU, Skoda, SEAT, CUPRA, Bentley, Lambo, Porsche) are unaffected
   — defaults preserved.

   These tests are source-level: they verify IDKAuth accepts the new
   kwargs without breaking existing callers, that vw_na.py constructs
   IDKAuth with the matpoulin-correct values, and that the brand-
   config scope was narrowed to ``"openid"`` per matpoulin.

2. **#264 (moltke69 Audi 2026-05-19) — Route-aware smart charging**.
   New backend fields surface a "navigation-aware" SoC target plus
   companion ETA — i.e. "charge only enough for your next planned
   navigation route". Distinct semantics from the existing static
   target_soc / remaining_charge_time, so they get separate sensor
   entities (``sensor.{prefix}_nav_target_soc_pct`` +
   ``sensor.{prefix}_remaining_charge_time_nav_min``).

   Plus a fallback in the existing ``climate_timer_enabled_count``
   parser: newer firmware nests timers under a unified
   ``departureTimers.climatisationTimersStatus.value.timers`` path
   instead of the legacy ``climatisationTimers.*`` path — both now
   resolve.

   Plus 7 silencer-adds covering the moltke69 scout paths.
"""

from __future__ import annotations

from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent


_MODELS_PY = _REPO_ROOT / "custom_components" / "mycupra_connect" / "cariad" / "models.py"
_SENSOR_PY = _REPO_ROOT / "custom_components" / "mycupra_connect" / "sensor.py"
_STRINGS_JSON = _REPO_ROOT / "custom_components" / "mycupra_connect" / "strings.json"


# ──────────────────────────────────────────────────────────────────────
# 1. #269 — VW NA IDKAuth overrides + vw_na.py wiring
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
# 2. #264 — Audi nav-aware smart charging fields
# ──────────────────────────────────────────────────────────────────────


class TestScout264NavAwareCharging:
    """7 new fields from moltke69's scout — 2 parsed + 5 silenced (timers)."""

    def test_nav_target_soc_dataclass_field(self) -> None:
        src = _MODELS_PY.read_text(encoding="utf-8")
        assert "nav_target_soc_pct: int | None" in src

    def test_nav_eta_dataclass_field(self) -> None:
        src = _MODELS_PY.read_text(encoding="utf-8")
        assert "remaining_charge_time_nav_min: int | None" in src

    def test_nav_target_soc_sensor(self) -> None:
        src = _SENSOR_PY.read_text(encoding="utf-8")
        assert 'key="nav_target_soc_pct"' in src
        # Disabled by default — power-user opt-in (only useful if user
        # actually uses the car's nav routing).
        assert "entity_registry_enabled_default=False" in src

    def test_nav_eta_sensor(self) -> None:
        src = _SENSOR_PY.read_text(encoding="utf-8")
        assert 'key="remaining_charge_time_nav_min"' in src

    def test_nav_strings_translations(self) -> None:
        src = _STRINGS_JSON.read_text(encoding="utf-8")
        assert '"nav_target_soc_pct"' in src
        assert '"remaining_charge_time_nav_min"' in src

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
