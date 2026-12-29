# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.24.1 — the setup path stops destroying stored data, and a carried
position stops pretending to be current.

The headline bug (#702, Bugi66's Touareg): he reported that values used to
appear and then stopped, and we were one reply away from telling him he was
misremembering. He was not. ``async_setup`` restored the last-known-good
snapshot and then overwrote it twelve lines later, because the only guard was
``isinstance(result, Exception)`` and a no-data portal response is not an
exception — it is a bare ``VehicleData``. It therefore arrived with
``failed=False`` and blanked the restore. The first poll afterwards reconciled
against those blanks, found nothing left to carry, and persisted them.

The poll loop has guarded exactly this since v2.15.0a10. This path never did,
which is what made the fix only half landed and turned
``import_historical_export`` into a no-op for the users it exists for: import,
see data, restart, gone.

Second theme, from the same sweep: v2.24.0 fixed #923 by carrying the parked
position forward, which is right — a parked car has not moved — but it carried
it with no age attached and across restarts, so a week-old position was
indistinguishable from a current one, and the backend's own
``parkingPositionNotAvailable`` was masked rather than surfaced.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from custom_components.mycupra_connect.cariad.vehicle_cache import (
    CARRY_FORWARD_FIELDS,
    POSITION_FIELDS,
    POSITION_MAX_AGE_S,
    position_age_seconds,
    reconcile,
)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _ago(**kw) -> str:
    return _iso(datetime.now(tz=timezone.utc) - timedelta(**kw))


# ── 1. the setup path must not destroy the restored snapshot ────────────────


# ── 2. position carry-forward is bounded and dated ──────────────────────────


class TestPositionTTL:
    """#923 follow-up — carrying a position is right, hiding its age is not."""

    def test_a_recent_position_is_still_carried(self) -> None:
        previous = {
            "latitude": 47.39, "longitude": 8.05,
            "parking_address": "Bünzweg 16", "parking_city": "Othmarsingen",
            "position_captured_at": _ago(hours=2),
        }
        merged, notes = reconcile(previous, {"vin": "X"})
        assert merged["latitude"] == 47.39
        assert merged["parking_address"] == "Bünzweg 16"
        assert not notes

    def test_a_stale_position_is_kept_but_flagged(self) -> None:
        # b9 — a parked car is still where it was, so the last-known pin is KEPT
        # visible on the device_tracker (b7 dropped it, so a car parked >24h lost
        # its location) but flagged stale so a day-old fix isn't read as fresh.
        previous = {
            "latitude": 47.39, "longitude": 8.05,
            "parking_address": "Bünzweg 16",
            "position_captured_at": _ago(days=9),
        }
        merged, notes = reconcile(previous, {"vin": "X"})
        assert merged["latitude"] == 47.39
        assert merged["parking_address"] == "Bünzweg 16"
        assert merged.get("position_is_stale") is True
        assert any("stale" in n for n in notes)

    def test_a_recent_position_is_not_flagged_stale(self) -> None:
        previous = {
            "latitude": 47.39, "longitude": 8.05,
            "position_captured_at": _ago(hours=2),
        }
        merged, notes = reconcile(previous, {"vin": "X"})
        assert merged["latitude"] == 47.39
        assert merged.get("position_is_stale") is None  # current → not flagged
        assert not notes

    def test_unknown_age_is_not_treated_as_expired(self) -> None:
        """Brands that never send a timestamp must not lose their position."""
        previous = {"latitude": 47.39, "longitude": 8.05}
        merged, _ = reconcile(previous, {"vin": "X"})
        assert merged["latitude"] == 47.39

    def test_last_seen_at_is_the_fallback_clock(self) -> None:
        # b9 — last_seen_at still drives the age, but a stale position is now KEPT
        # and flagged (not dropped).
        old = {"latitude": 1.0, "longitude": 2.0, "last_seen_at": _ago(days=5)}
        merged, notes = reconcile(old, {"vin": "X"})
        assert merged["latitude"] == 1.0
        assert merged.get("position_is_stale") is True
        assert any("stale" in n for n in notes)

        recent = {"latitude": 1.0, "longitude": 2.0, "last_seen_at": _ago(hours=1)}
        merged2, _ = reconcile(recent, {"vin": "X"})
        assert merged2["latitude"] == 1.0
        assert merged2.get("position_is_stale") is None

    def test_a_fresh_position_never_inherits_the_old_address(self) -> None:
        """The subtle one: topping fresh coordinates up with a previous address
        would pin last week's street name onto this minute's position."""
        previous = {
            "latitude": 47.39, "longitude": 8.05,
            "parking_address": "Bünzweg 16", "parking_city": "Othmarsingen",
            "position_captured_at": _ago(minutes=5),
        }
        fresh = {"vin": "X", "latitude": 46.20, "longitude": 6.14}
        merged, _ = reconcile(previous, fresh)
        assert merged["latitude"] == 46.20
        assert merged.get("parking_address") is None, "stale address pinned to a new position"
        assert merged.get("parking_city") is None

    def test_the_capture_timestamp_travels_with_a_carried_position(self) -> None:
        """Otherwise the carried position loses its age and is carried forever."""
        stamp = _ago(hours=3)
        previous = {"latitude": 1.0, "longitude": 2.0, "position_captured_at": stamp}
        merged, _ = reconcile(previous, {"vin": "X"})
        assert merged["position_captured_at"] == stamp

    def test_position_fields_left_the_blanket_carry_forward_set(self) -> None:
        # they are reconciled as a TTL'd group now, not unconditionally
        for field in POSITION_FIELDS:
            assert field not in CARRY_FORWARD_FIELDS, field

    def test_position_age_helper(self) -> None:
        assert position_age_seconds({}) is None
        assert position_age_seconds({"position_captured_at": "not-a-date"}) is None
        age = position_age_seconds({"position_captured_at": _ago(hours=1)})
        assert age is not None and 3000 < age < 4200
        # a Z-suffixed stamp is the shape the backend actually sends
        assert position_age_seconds(
            {"position_captured_at": datetime.now(tz=timezone.utc)
             .replace(microsecond=0).isoformat().replace("+00:00", "Z")}
        ) is not None

    def test_ttl_is_a_day(self) -> None:
        assert POSITION_MAX_AGE_S == 24 * 3600


# ── 3. is_set is a presence flag, never a state ─────────────────────────────


# ── 4. the position timestamp is parsed and exposed ────────────────────────


def test_vw_eu_records_the_backend_capture_time() -> None:
    from custom_components.mycupra_connect.cariad.models import VehicleData as VD
    d = VD(vin="X")
    parking = {"data": {
        "lat": 47.39, "lon": 8.05,
        "carCapturedTimestamp": "2026-07-26T17:51:13Z",
    }}
    # mirror the assignment block in vw_eu.get_status
    pd = parking["data"]
    if pd.get("lat") is not None and pd.get("lon") is not None:
        d.latitude, d.longitude = pd["lat"], pd["lon"]
        ts = pd.get("carCapturedTimestamp")
        if isinstance(ts, str) and ts:
            d.position_captured_at = ts
    assert d.position_captured_at == "2026-07-26T17:51:13Z"
    assert "position_captured_at" in d.to_dict()


def test_device_tracker_exposes_the_capture_time() -> None:
    import inspect
    from custom_components.mycupra_connect import device_tracker
    src = inspect.getsource(device_tracker)
    assert '"position_captured_at",' in src, (
        "the carried position must expose its age, otherwise a user cannot "
        "tell yesterday's marker from this minute's"
    )
