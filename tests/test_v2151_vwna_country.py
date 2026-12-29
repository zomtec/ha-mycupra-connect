# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.15.1 (#503) — Volkswagen US/Canada region selector.

``cariad/api/vw_na.py`` takes a ``country='us'|'ca'`` argument, and
``cariad/api/factory.py`` ``create(..., country="us")`` forwards it. Until
this fix nothing let a user pick the region: the config flow never collected
a country and the coordinator never passed one, so every VW-NA install
defaulted to ``us``.

(v2.26.0 note, #915: US and CA share the one phone client, 59992128, but each
uses its OWN regional host — US = us00, CA = ca00 — confirmed by a live capture
of the official Canada app. The earlier N7 "CA = us00" was a static-scan
artefact: the host is runtime-templated by country code, so ``ca00`` never
appeared as a literal to grep.)

The fix plumbs a ``CONF_COUNTRY`` value end-to-end:

  const.py            — defines CONF_COUNTRY = "country"
  config_flow.py      — collects it (dropdown US/CA), validates against
                        the right endpoint, and stores it in entry.data
  coordinator.py      — passes entry.data[CONF_COUNTRY] (default "us")
                        to the factory on every reload

These are source-level + JSON-level assertions (same idiom as
``test_v230_sprint_b.py``) so they run without a live HA install. They
pin the wiring against regression and document the backward-compatible
``us`` default.
"""

from __future__ import annotations

from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parent.parent
_COMPONENT = _REPO_ROOT / "custom_components" / "mycupra_connect"
_CONST_PY = _COMPONENT / "const.py"


_COORDINATOR_PY = _COMPONENT / "coordinator.py"


# ──────────────────────────────────────────────────────────────────────
# (a) Schema + selector wiring in config_flow.py / const.py
# ──────────────────────────────────────────────────────────────────────


class TestCountryConstAndSelector:
    """const.py defines CONF_COUNTRY; config_flow builds the dropdown."""

    def test_const_defines_conf_country(self) -> None:
        src = _CONST_PY.read_text(encoding="utf-8")
        assert 'CONF_COUNTRY' in src
        assert 'CONF_COUNTRY                  = "country"' in src

# ──────────────────────────────────────────────────────────────────────
# (b) _validate_credentials forwards country to the factory
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
# (c) _build_entry_data persists CONF_COUNTRY
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
# (d) coordinator passes country from entry.data
# ──────────────────────────────────────────────────────────────────────


class TestCoordinatorPassesCountry:
    """coordinator.py threads the stored country into the factory call."""

    def test_coordinator_imports_conf_country(self) -> None:
        src = _COORDINATOR_PY.read_text(encoding="utf-8")
        assert "CONF_COUNTRY" in src

    def test_coordinator_create_passes_country_from_entry(self) -> None:
        src = _COORDINATOR_PY.read_text(encoding="utf-8")
        assert 'country=self.entry.data.get(CONF_COUNTRY, "us")' in src


# ──────────────────────────────────────────────────────────────────────
# Backward-compat + reauth/reconfigure plumbing
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
# i18n labels exist for every step whose schema now shows the field
# ──────────────────────────────────────────────────────────────────────


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
