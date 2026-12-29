# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Škoda garage document → three read-only diagnostics (MyŠkoda 8.18.0).

``GET api/v2/garage/vehicles/{vin}`` returns ``VehicleDto`` (cz.myskoda.api.
bff_garage.v2). The integration already fetches it for the capability gate, but
dropped three fields the app reads:

* ``sunset2g3gImpact`` — whether the car's 3G modem is affected by the 2G/3G
  network shutdown. The app maps seven values (``OCU_3G_NOT_UPGRADABLE`` …) in
  ``uk0/b.a(VehicleDto)``; surfaced verbatim as a diagnostic string sensor.
* ``capabilities[].statuses`` + ``serviceExpiration`` — why a service is
  restricted (``LICENSE_EXPIRED``, ``INSUFFICIENT_SPIN``, ``WORKSHOP_MODE`` …) and
  when its licence ends. Surfaced through the existing ``connected_services``
  attribute of the ``capabilities_count`` sensor. Display only: the capability
  gate stays permissive (never hide a control on a status).
* ``workshopModeEnabled`` — diagnostic binary sensor.
"""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from homeassistant.const import EntityCategory

from custom_components.mycupra_connect.cariad.models import VehicleData
from custom_components.mycupra_connect.coordinator import (
    VagConnectCoordinator,
    _skoda_garage_extras,
)

VIN = "TMBJJ7NX0PY000001"


_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "mycupra_connect"


# ── client: get_capabilities ─────────────────────────────────────────────────


# ── coordinator helper ───────────────────────────────────────────────────────


def test_connected_services_capped_at_40_keeping_restricted_rows() -> None:
    caps = [{"id": f"CAP_{i:03d}", "statuses": []} for i in range(60)]
    caps.append({"id": "TRAILER", "statuses": ["WORKSHOP_MODE"]})
    rows = _skoda_garage_extras({"capabilities": caps})["connected_services"]
    assert len(rows) == 40
    assert rows[0]["id"] == "TRAILER"


def test_no_extras_from_garbage() -> None:
    assert _skoda_garage_extras(None) == {}
    assert _skoda_garage_extras({"capabilities": "x"}) == {}


def test_false_workshop_mode_survives_the_helper() -> None:
    assert _skoda_garage_extras({"workshopModeEnabled": False}) == {
        "workshop_mode": False,
    }


# ── coordinator._enrich ──────────────────────────────────────────────────────


def _coord(brand: str, caps: dict[str, Any] | None) -> VagConnectCoordinator:
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.hass = MagicMock()
    coord.hass.async_add_executor_job = AsyncMock(return_value=None)
    coord.entry = MagicMock()
    coord.entry.data = {"brand": brand, "username": "t@t.com", "password": "x",
                        "spin": "", "update_interval": 300}
    coord._vehicles_lock = threading.Lock()
    coord._cariad_client = MagicMock()
    coord._cariad_client._image_data = {}
    coord.vehicle_static_info = {}
    coord.vehicle_capabilities = {VIN: caps} if caps is not None else {}
    coord._was_available = True
    coord.data = None
    coord.refresh_static_info = AsyncMock()  # type: ignore[method-assign]
    coord.refresh_capabilities = AsyncMock()  # type: ignore[method-assign]
    return coord


def _enrich(coord: VagConnectCoordinator, data: dict[str, Any]) -> dict[str, Any]:
    data.setdefault("latitude", None)
    data.setdefault("longitude", None)
    return asyncio.run(coord._enrich(data))


def test_enrich_without_cached_document_adds_nothing() -> None:
    out = _enrich(_coord("skoda", None), {"vin": VIN})
    assert out.get("workshop_mode") is None
    assert out.get("connectivity_sunset_impact") is None


def test_enrich_refreshes_the_garage_document_lazily_for_skoda_only() -> None:
    sk = _coord("skoda", None)
    _enrich(sk, {"vin": VIN})
    sk.refresh_capabilities.assert_awaited_once_with(VIN)
    au = _coord("audi", None)
    _enrich(au, {"vin": VIN})
    au.refresh_capabilities.assert_not_awaited()


# ── coordinator.refresh_capabilities: an empty answer keeps the last document ─


def _refresh(previous: dict[str, Any] | None, answer: Any) -> VagConnectCoordinator:
    coord = VagConnectCoordinator.__new__(VagConnectCoordinator)
    coord.entry = MagicMock()
    coord.entry.data = {"brand": "skoda"}
    coord._cariad_client = MagicMock()
    coord._cariad_client._tokens = SimpleNamespace(strategy="")
    if isinstance(answer, Exception):
        coord._cariad_client.get_capabilities = AsyncMock(side_effect=answer)
    else:
        coord._cariad_client.get_capabilities = AsyncMock(return_value=answer)
    coord.vehicle_capabilities = {VIN: previous} if previous is not None else {}
    coord._capabilities_fetched_at = {}
    asyncio.run(coord.refresh_capabilities(VIN, force=True))
    return coord


def test_empty_answer_is_stored_when_nothing_was_held() -> None:
    assert _refresh(None, {}).vehicle_capabilities[VIN] == {}


# ── entities ─────────────────────────────────────────────────────────────────


def test_vehicle_data_fields_default_to_none() -> None:
    d = VehicleData(vin=VIN)
    assert d.workshop_mode is None
    assert d.connectivity_sunset_impact is None


def test_workshop_mode_binary_sensor_is_diagnostic_and_data_gated() -> None:
    from custom_components.mycupra_connect import binary_sensor as bs

    desc = next(d for d in bs.BINARY_DESCRIPTIONS if d.key == "workshop_mode")
    assert desc.data_key == "workshop_mode"
    assert desc.translation_key == "workshop_mode"
    assert desc.entity_category is EntityCategory.DIAGNOSTIC
    assert "workshop_mode" in bs._DATA_PRESENT_REQUIRED


def test_sunset_sensor_is_a_plain_string_and_data_gated() -> None:
    from custom_components.mycupra_connect import sensor as sn

    desc = next(d for d in sn.SENSOR_DESCRIPTIONS
                if d.key == "connectivity_sunset_impact")
    assert desc.data_key == "connectivity_sunset_impact"
    assert desc.entity_category is EntityCategory.DIAGNOSTIC
    # Verbatim string, like readiness_software_update_status (#1333): an ENUM
    # would drop a value the app adds later.
    assert desc.device_class is None
    assert not getattr(desc, "options", None)
    assert "connectivity_sunset_impact" in sn._DATA_PRESENT_REQUIRED


def test_entity_names_exist_in_strings_and_every_translation() -> None:
    files = [_PKG / "strings.json", *sorted((_PKG / "translations").glob("*.json"))]
    assert len(files) == 13
    for f in files:
        ent = json.loads(f.read_text(encoding="utf-8"))["entity"]
        assert ent["binary_sensor"]["workshop_mode"]["name"], f.name
        assert ent["sensor"]["connectivity_sunset_impact"]["name"], f.name
