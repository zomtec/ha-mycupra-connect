# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""vw.de master-data must survive a NON-PRIMARY relation.

Verified live 2026-08-26 against a guest account on a family Golf GTE: the rich
``details`` endpoint (engine / year / colour-text / ``specifications`` list) is
the vehicle-FILE service and 403s for anyone who isn't the primary user, but the
flat ``data`` endpoint still returns ``modelName`` + colour code. Before the fix,
``get_master_data`` read ``details`` first with ``soft=True`` — a 403 there raised
and aborted before ``data`` was ever read, so a guest car got NO model name even
though ``data`` carried it. The reads are now ``optional`` so a per-car 4xx
degrades to None and the other endpoint still fills what it can.
"""
from __future__ import annotations



from custom_components.mycupra_connect.cariad._channel_merge import merge_channels
from custom_components.mycupra_connect.cariad.models import VehicleData

_VIN = "WVWZZZTESTVHN0001"


def test_supplementary_model_and_engine_fill_the_empty_primary() -> None:
    # End-to-end: the master-data model/engine reach the merged device record when
    # the primary channel left them empty (portal "Volkswagen (2023)", no model).
    primary = VehicleData(vin=_VIN)          # portal read: no model / engine_power
    supp = VehicleData(vin=_VIN)             # vw.de read
    supp.model = "Golf GTE Plug in Hybrid 1,4 l TSI Plug-In-Hybrid"
    supp.engine_power = "110 kW (150 PS)"
    merged = merge_channels([
        ("eu_data_act", primary),
        ("website_authproxy", supp),
    ])
    assert merged.model == supp.model
    assert merged.engine_power == "110 kW (150 PS)"


def test_real_primary_model_is_not_overwritten() -> None:
    primary = VehicleData(vin=_VIN)
    primary.model = "ID.4"
    supp = VehicleData(vin=_VIN)
    supp.model = "Golf GTE Plug in Hybrid 1,4 l TSI Plug-In-Hybrid"
    merged = merge_channels([("bff", primary), ("website_authproxy", supp)])
    assert merged.model == "ID.4"
