# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.15.10 — real push BETA activation, fully mocked (no network).

The v1.18.0 / v1.19.0 / v1.23.0 foundation tests cover the state
machine + lifecycle with ``_connect_and_listen`` patched out. This
file exercises the REAL connect path now that it's wired, with the
network deps mocked so nothing touches a broker or Firebase:

  * ``firebase_messaging.FcmPushClient`` / ``FcmRegisterConfig`` are
    replaced with fakes whose ``checkin_or_register`` returns a canned
    token and whose ``start`` / ``stop`` are no-ops.
  * ``aiomqtt.Client`` (Skoda) is replaced with a fake async-context
    client exposing ``subscribe`` + an empty ``messages`` async iterator.
  * the subscription-POST seam ``_http_post_subscription`` /
    ``_post_cariad_subscription`` is captured so we can assert the
    EXACT body shipped per brand without an aiohttp session.

Coverage per the v2.15.10 task:
  (a) ``_resolve_fcm_credentials`` returns the correct per-brand creds
  (b) the connect path builds the right subscription body per brand
  (c) ``_decode_*`` maps a sample payload to a ``PushUpdateEvent``
  (d) the circuit-breaker trips after 3 consecutive connect failures

No live car / broker / Firebase project is contacted.
"""

from __future__ import annotations

import asyncio
import sys
import types
from unittest.mock import AsyncMock

import pytest


@pytest.fixture
def mock_token_provider():
    return AsyncMock(return_value="fake-oauth-token-789")


@pytest.fixture
def mock_callback():
    return AsyncMock()


# ─────────────────────────────────────────────────────────────────────────────
# Fake network deps injected via sys.modules so the lazy imports inside
# ``_connect_and_listen`` resolve to no-network doubles.
# ─────────────────────────────────────────────────────────────────────────────


class _FakeFcmClient:
    """Stand-in for ``firebase_messaging.FcmPushClient``.

    Records the positional ctor args so a test can assert the config the
    manager built, exposes the async register/start/stop the manager
    awaits, and lets a test push a notification through the stored
    callback to exercise the decode path.
    """

    instances: list["_FakeFcmClient"] = []

    def __init__(self, callback, config, creds, creds_cb):  # noqa: ANN001
        self.callback = callback
        self.config = config
        self.creds = creds
        self.creds_cb = creds_cb
        self.started = False
        self.stopped = False
        _FakeFcmClient.instances.append(self)

    async def checkin_or_register(self):  # noqa: ANN201
        return "FAKE-FCM-TOKEN-abc123"

    async def start(self):  # noqa: ANN201
        self.started = True

    async def stop(self):  # noqa: ANN201
        self.stopped = True


class _FakeFcmRegisterConfig:
    """Stand-in for ``firebase_messaging.FcmRegisterConfig`` — captures
    the exact positional args (project_id, app_id, api_key, sender_id)."""

    def __init__(self, project_id, app_id, api_key, sender_id):  # noqa: ANN001
        self.project_id = project_id
        self.app_id = app_id
        self.api_key = api_key
        self.sender_id = sender_id


@pytest.fixture
def fake_firebase(monkeypatch):
    """Inject a fake ``firebase_messaging`` module + reset instances."""
    _FakeFcmClient.instances = []
    mod = types.ModuleType("firebase_messaging")
    mod.FcmPushClient = _FakeFcmClient
    mod.FcmRegisterConfig = _FakeFcmRegisterConfig
    monkeypatch.setitem(sys.modules, "firebase_messaging", mod)
    return mod


# ═════════════════════════════════════════════════════════════════════════════
# (a) Per-brand credential resolution
# ═════════════════════════════════════════════════════════════════════════════


class TestResolverPerBrand:

    def test_cupra_vs_seat_shared_project_per_brand_app_id(self):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            _FCM_API_KEY,
            _FCM_APP_ID,
            _FCM_PROJECT_ID,
            _FCM_SENDER_ID,
        )

        # SHARED Firebase project, per-brand app_id.
        assert _FCM_PROJECT_ID == "ola-apps-prod"
        assert _FCM_SENDER_ID == "530284123617"
        assert _FCM_API_KEY == "AIzaSyCoSp1zitklb1EDj5yQumN0VNhDizJQHLk"
        assert _FCM_APP_ID["cupra"] == "1:530284123617:android:9b9ba5a87c7ffd37fbeea0"
        assert _FCM_APP_ID["seat"] == "1:530284123617:android:d6187613ac3d7b08fbeea0"
        assert _FCM_APP_ID["cupra"] != _FCM_APP_ID["seat"]

# ═════════════════════════════════════════════════════════════════════════════
# (b) Connect path builds the correct per-brand subscription body
# ═════════════════════════════════════════════════════════════════════════════


class TestSubscriptionBodyCupraSeat:
    @pytest.mark.asyncio
    async def test_ola_body_shape_per_vin(
        self, fake_firebase, mock_callback, mock_token_provider, monkeypatch
    ):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
            _FCM_APP_ID,
            _OLA_BASE,
            _SUBSCRIPTIONS_PATH,
        )
        from custom_components.mycupra_connect.cariad.push.base import (
            PushManagerState,
        )

        posts: list[tuple[str, dict, str]] = []

        async def fake_post(url, body, access_token):  # noqa: ANN001
            posts.append((url, body, access_token))

        m = CupraSeatPushManager(
            mock_callback,
            user_id="ola-user-uuid",
            access_token_provider=mock_token_provider,
            vins=["VINCUPRA0000001", "VINCUPRA0000002"],
            brand="cupra",
        )
        monkeypatch.setattr(m, "_http_post_subscription", fake_post)
        monkeypatch.setattr(m, "_lazy_check_dependencies", lambda: None)

        await m.start()
        # Let the loop reach CONNECTED (register + subscribe + start()).
        for _ in range(50):
            if m.state == PushManagerState.CONNECTED:
                break
            await asyncio.sleep(0.01)
        assert m.state == PushManagerState.CONNECTED

        # One POST per VIN (per-VIN, not bulk — GROUNDED pycupra).
        assert len(posts) == 2
        url, body, token = posts[0]
        assert url == f"{_OLA_BASE}{_SUBSCRIPTIONS_PATH}"
        assert token == "fake-oauth-token-789"
        # GROUNDED body shape (pycupra connection.py::subscribe).
        assert body == {
            "deviceId": _FCM_APP_ID["cupra"],
            "locale": "en_GB",
            "services": {"charging": True, "climatisation": True},
            "token": "FAKE-FCM-TOKEN-abc123",
            "userId": "ola-user-uuid",
            "vin": "VINCUPRA0000001",
        }
        # deviceId is the GCM app_id, NOT the FCM token — distinct values.
        assert body["deviceId"] != body["token"]
        # No windowHeating flag (drop-per-GROUND-B).
        assert "windowHeating" not in body["services"]

        # Config the manager built for the FCM register.
        cfg = fake_firebase.FcmRegisterConfig
        inst = _FakeFcmClient.instances[-1]
        assert isinstance(inst.config, cfg)
        assert inst.config.project_id == "ola-apps-prod"
        assert inst.config.app_id == _FCM_APP_ID["cupra"]

        await m.stop()
        assert m.state == PushManagerState.STOPPED

    @pytest.mark.asyncio
    async def test_seat_uses_seat_app_id(
        self, fake_firebase, mock_callback, mock_token_provider, monkeypatch
    ):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
            _FCM_APP_ID,
        )
        from custom_components.mycupra_connect.cariad.push.base import (
            PushManagerState,
        )

        posts: list[dict] = []

        async def fake_post(url, body, access_token):  # noqa: ANN001
            posts.append(body)

        m = CupraSeatPushManager(
            mock_callback,
            user_id="u",
            access_token_provider=mock_token_provider,
            vins=["VINSEAT00000001"],
            brand="seat",
        )
        monkeypatch.setattr(m, "_http_post_subscription", fake_post)
        monkeypatch.setattr(m, "_lazy_check_dependencies", lambda: None)
        await m.start()
        for _ in range(50):
            if m.state == PushManagerState.CONNECTED:
                break
            await asyncio.sleep(0.01)
        assert m.state == PushManagerState.CONNECTED
        assert posts[0]["deviceId"] == _FCM_APP_ID["seat"]
        await m.stop()


# ═════════════════════════════════════════════════════════════════════════════
# (c) Decode maps a sample payload to a PushUpdateEvent
# ═════════════════════════════════════════════════════════════════════════════


class TestDecode:
    def test_cupra_seat_decode_type_discriminator(self):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
        )

        # GROUNDED shape (pycupra vehicle.py::onNotification): nested
        # under ``data`` with a kebab-case ``type`` + optional requestId
        # + JSON-string ``payload``. No vin in data → subscription vin.
        raw = {
            "data": {
                "type": "charging-status-changed",
                "requestId": "req-42",
                "payload": '{"description":{"values":["zoneA"]}}',
            }
        }
        ev = CupraSeatPushManager._decode_fcm_payload(
            raw, default_vin="VINCUPRA0000001"
        )
        assert ev is not None
        assert ev.vin == "VINCUPRA0000001"
        assert ev.event_type == "charging-status-changed"
        assert ev.raw_payload["requestId"] == "req-42"
        # payload JSON-string parsed to a dict.
        assert ev.raw_payload["payload"] == {
            "description": {"values": ["zoneA"]}
        }

    def test_cupra_seat_decode_no_type_dropped(self):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
        )

        assert (
            CupraSeatPushManager._decode_fcm_payload(
                {"data": {"foo": "bar"}}, default_vin="V"
            )
            is None
        )

    def test_cupra_seat_decode_no_vin_dropped(self):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
        )

        # type present but no subscription vin and none in payload → drop.
        assert (
            CupraSeatPushManager._decode_fcm_payload(
                {"data": {"type": "charging-status-changed"}},
                default_vin=None,
            )
            is None
        )

    @pytest.mark.asyncio
    async def test_fcm_notification_bridge_emits(
        self, mock_callback, mock_token_provider
    ):
        """The SYNC firebase callback bridge schedules the async decode
        + emit on the captured loop, producing a coordinator event."""
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
        )

        m = CupraSeatPushManager(
            mock_callback,
            user_id="u",
            access_token_provider=mock_token_provider,
            vins=["VINCUPRA0000001"],
            brand="cupra",
        )
        m._loop = asyncio.get_running_loop()
        m._on_fcm_notification(
            {"data": {"type": "charging-status-changed"}}
        )
        # Let the scheduled task run.
        await asyncio.sleep(0.05)
        assert mock_callback.await_count == 1
        event = mock_callback.await_args.args[0]
        assert event.event_type == "charging-status-changed"
        assert event.vin == "VINCUPRA0000001"


# ═════════════════════════════════════════════════════════════════════════════
# (d) Circuit-breaker trips on repeated connect failure
# ═════════════════════════════════════════════════════════════════════════════


class TestCircuitBreakerTripsOnConnectFailure:
    @pytest.mark.asyncio
    async def test_cupra_seat_breaker_trips_after_three_failures(
        self, mock_callback, mock_token_provider, monkeypatch
    ):
        from custom_components.mycupra_connect.cariad.push.cupra_seat_fcm import (
            CupraSeatPushManager,
        )
        from custom_components.mycupra_connect.cariad.push.base import (
            PushManagerState,
        )

        m = CupraSeatPushManager(
            mock_callback,
            user_id="u",
            access_token_provider=mock_token_provider,
            vins=["VINCUPRA0000001"],
            brand="cupra",
        )
        monkeypatch.setattr(m, "_lazy_check_dependencies", lambda: None)
        # Accelerate backoff so 3 failures happen fast.
        m._backoff_seconds = 0.01
        monkeypatch.setattr(m, "_advance_backoff", lambda: None)

        async def boom():
            raise RuntimeError("simulated connect failure")

        monkeypatch.setattr(m, "_connect_and_listen", boom)

        await m.start()
        # Wait for the breaker to trip (3 strikes) or the loop to exit.
        for _ in range(200):
            if m.is_tripped or (
                m._loop_task is not None and m._loop_task.done()
            ):
                break
            await asyncio.sleep(0.01)
        assert m.strike_count >= 3
        assert m.state == PushManagerState.TRIPPED
        await m.stop()
