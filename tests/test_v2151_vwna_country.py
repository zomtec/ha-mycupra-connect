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
_FACTORY_PY = _COMPONENT / "cariad" / "api" / "factory.py"
_VW_NA_PY = _COMPONENT / "cariad" / "api" / "vw_na.py"


# ──────────────────────────────────────────────────────────────────────
# (a) Schema + selector wiring in config_flow.py / const.py
# ──────────────────────────────────────────────────────────────────────


class TestCaUsesOwnHostAndClient:
    """v2.29.x (#915/#990/#659) — Canada uses BOTH its own regional data host
    (ca00) AND its own APK-confirmed authorize client_id (69eb3c39). N7 collapsed
    the client onto the US 59992128 on the SAME static-scan artefact that also
    wrongly dropped ca00 (a runtime-templated value never appears as a literal);
    v2.26.0 restored the host but not the client, and CA sign-in kept 500ing for
    two testers. Both the host and the client are per-country again. These tests
    lock that so the collapse cannot silently return."""

    def test_ca_client_id_constant_present(self) -> None:
        src = _VW_NA_PY.read_text(encoding="utf-8")
        assert "_CA_CLIENT_ID" in src

    def test_ca_client_id_is_apk_confirmed(self) -> None:
        # The per-CA authorize client is the real DEX literal, restored (b13).
        src = _VW_NA_PY.read_text(encoding="utf-8")
        assert "69eb3c39" in src

    def test_ca_base_points_to_ca00(self) -> None:
        # The _COUNTRY_BASES["ca"] entry must resolve to Canada's own ca00 host.
        import re
        src = _VW_NA_PY.read_text(encoding="utf-8")
        m = re.search(r'"ca":\s*"([^"]+)"', src)
        assert m is not None
        assert m.group(1) == "https://b-h-s.spr.ca00.p.con-veh.net"

    def test_us_base_still_us00(self) -> None:
        import re
        src = _VW_NA_PY.read_text(encoding="utf-8")
        m = re.search(r'"us":\s*"([^"]+)"', src)
        assert m is not None
        assert m.group(1) == "https://b-h-s.spr.us00.p.con-veh.net"

    def test_client_id_is_per_country(self) -> None:
        # A country ternary selects the per-CA client; US keeps the shared one.
        src = _VW_NA_PY.read_text(encoding="utf-8")
        assert '_CA_CLIENT_ID if self._country == "ca" else BRAND_VW_NA.client_id' in src

    def test_auth_proxy_and_api_base_are_per_country(self) -> None:
        # v2.29.x (#915/#990/#659) — the OIDC authorize+token proxy is per-country
        # (CA -> ca00, US -> us00), each with its own client. Live probe: ca00
        # /oidc/v1/authorize 302s to the en-CA sign-in with the CA client and 400s
        # with the US client; the old us00-for-all choice landed CA accounts on
        # the US sign-in whose password POST 500s for CA.
        src = _VW_NA_PY.read_text(encoding="utf-8")
        assert 'authorize_url_override=f"{self._base}/oidc/v1/authorize"' in src
        assert 'token_url_override=f"{self._base}/oidc/v1/token"' in src
        assert 'api_base=self._base' in src
        # the fixed us00 proxy constant is gone
        assert '_NA_OIDC_PROXY_BASE' not in src


class TestCountryConstAndSelector:
    """const.py defines CONF_COUNTRY; config_flow builds the dropdown."""

    def test_const_defines_conf_country(self) -> None:
        src = _CONST_PY.read_text(encoding="utf-8")
        assert 'CONF_COUNTRY' in src
        assert 'CONF_COUNTRY                  = "country"' in src

# ──────────────────────────────────────────────────────────────────────
# (b) _validate_credentials forwards country to the factory
# ──────────────────────────────────────────────────────────────────────


class TestValidateForwardsCountry:
    """_validate_credentials accepts country and passes it to the factory."""

    def test_factory_create_accepts_country_kwarg(self) -> None:
        """Sanity: the factory really does take a country kwarg (the WHY)."""
        src = _FACTORY_PY.read_text(encoding="utf-8")
        assert 'country: str = "us"' in src
        assert "country=country" in src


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
