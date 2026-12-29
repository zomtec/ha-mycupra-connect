# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#465 (toglo) — vw.de STATIC master data survives a walled / omitted poll.

toglo runs a portal-primary VW (EU Data Act primary + supplementary vw.de) whose
live vw.de reads are walled per-car. Two gaps this pins:

1. ``vehicle_cache.reconcile`` never carried the vw.de-ONLY static master data
   (model / year / colour / engine power / plate / nickname / render images), so
   a supplementary poll that lacked them blanked those attributes to "unknown"
   with no last-known fallback — even though they are immutable per car.
2. ``WebsiteAuthProxyConnector.get_vehicle_data`` aborted the whole poll the
   moment a CORE read (relations/charging/maintenance) hit a per-car wall, so the
   INDEPENDENT tail reads (exterior renders + model master data) — which may still
   answer — never ran, and nothing named WHICH read was walled. The tail now runs
   best-effort on a walled poll, the wall is recorded (probe_outcomes + one INFO
   line, host+path masked), and the core exception is re-raised so the caller's
   refresh+retry is unchanged.
"""
from __future__ import annotations



from custom_components.mycupra_connect.cariad.vehicle_cache import (
    STATIC_MASTER_FIELDS,
    reconcile,
)

# ── (A) reconcile carry-forward of the immutable vw.de master data ──────────────

class TestStaticMasterCarryForward:
    def test_static_fields_survive_an_empty_supplementary_poll(self) -> None:
        prev = {
            "model": "Tayron",
            "model_year": 2026,
            "exterior_color": "Deep Black",
            "engine_power": "110 kW (150 PS)",
            "license_plate": "AG 123456",
            "vehicle_nickname": "Toglo's Tayron",
            "image_urls": {"side_left": "https://vw.example/1.png"},
        }
        # a poll with none of the vw.de supplement present
        fresh = {"odometer_km": 12_345}
        merged, _notes = reconcile(prev, fresh)
        for field in STATIC_MASTER_FIELDS:
            assert merged[field] == prev[field], field

    def test_image_urls_empty_dict_keeps_previous(self) -> None:
        # image_urls defaults to {} (models.py __post_init__), NOT None — a bare
        # ``is None`` carry would miss it, so the truthiness test is load-bearing.
        prev = {"image_urls": {"front": "https://vw.example/f.png"}}
        merged, _ = reconcile(prev, {"image_urls": {}})
        assert merged["image_urls"] == {"front": "https://vw.example/f.png"}

    def test_empty_string_and_empty_list_are_held(self) -> None:
        prev = {"model": "Tayron", "exterior_color": "Deep Black"}
        merged, _ = reconcile(prev, {"model": "", "exterior_color": []})
        assert merged["model"] == "Tayron"
        assert merged["exterior_color"] == "Deep Black"

    def test_fresh_truthy_value_always_wins(self) -> None:
        prev = {"model": "Tayron", "image_urls": {"a": "https://vw.example/a.png"}}
        fresh = {"model": "Tiguan", "image_urls": {"b": "https://vw.example/b.png"}}
        merged, _ = reconcile(prev, fresh)
        assert merged["model"] == "Tiguan"
        assert merged["image_urls"] == {"b": "https://vw.example/b.png"}

    def test_no_previous_returns_fresh_untouched(self) -> None:
        fresh = {"model": "Tayron"}
        merged, notes = reconcile(None, fresh)
        assert merged == fresh
        assert notes == []


# ── (B) authproxy: a walled core read still runs the tail and returns its data ──
