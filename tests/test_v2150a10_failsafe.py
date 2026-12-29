# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.15.0a10 — failsafe batch.

Two independent fixes from the failsafe audit + a live tester log:

1. PORTAL no-data carry-over flag (#481-residue). A portal timeout/outage makes
   ``get_vehicle_data`` return a *bare* VehicleData. The coordinator used to treat
   that as a successful poll and overwrite SoC/odometer with blanks (+ reset the
   failure counter + stamp last-good). The connector now flags such a poll
   ``no_data=True`` so the coordinator can keep the previous good values visible.
   A brand-new car (no prior data) still falls through and appears.

2. MBB read no-refresh-storm. The MBB operationList/VSR reads are data-plane
   ACL-blocked (401). The default ``_mbb_get`` 401→refresh fired every poll and
   tripped the refresh-storm guard ("pausing to prevent IP ban", seen live). The
   read callers now pass ``_retry=False`` so an ACL 401 never triggers a refresh.
"""
from __future__ import annotations



from custom_components.mycupra_connect.cariad.models import VehicleData

class TestPortalNoDataFlag:

    def test_default_vehicledata_no_data_is_false(self) -> None:
        """Every other channel returns a plain VehicleData → defaults no_data
        False, so the coordinator carry-over branch never fires for them."""
        assert VehicleData(vin="X").no_data is False
