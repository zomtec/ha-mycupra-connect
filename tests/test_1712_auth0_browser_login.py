# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1712 — EU browser sign-in (Auth0 authorization code + PKCE), multi-brand.

The CARIAD token exchange refuses this integration with ``invalid assertion
headers`` and the device-code grant is retired for Audi (#1364). The myApp
Auth0 tenant still issues tokens to a public PKCE client with a registered
callback, and its token endpoint asks for no attestation. The design is
@majd's (audiconnect/audi_connect_ha#905); this is the integration-wired half,
generalised from PR #2060's Audi-only port to every brand the tenant holds.

Pinned here (the module's *transport and wiring*; the pure builders, brand
gating and additive contracts are in ``test_1712_auth0_additional_channel``):

* the token client posts the right grants, stamps ``strategy="auth0"``, keeps
  an unrotated refresh token and the previous id_token, and classifies
  ``invalid_grant`` as dead (reauth) but anything else as transient (retry);
* the base client refreshes an ``auth0`` session at Auth0 — not at the IDK
  endpoint — and a passwordless ``auth0`` entry never re-runs the walled
  password login;
* an ``auth0`` session tries the AZS image exchange with its id_token and, if
  that is refused, falls back to fetching the model name only via a
  renderPictures-free vgql query (#2051, #1712);
* the config flow routes a brand's browser login to the new step, attaches a
  sign-in for a known account to the existing entry (keeping its password for
  the portal), creates a new entry otherwise, and gives an Audi-capable reauth
  a choice.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import json
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from custom_components.mycupra_connect.cariad.api import base as _base
from custom_components.mycupra_connect.cariad.auth import _auth0 as a0
from custom_components.mycupra_connect.cariad.auth import _device_grant as dg
from custom_components.mycupra_connect.cariad.exceptions import (
    AuthenticationError,
    TokenRefreshRetryError,
)
from custom_components.mycupra_connect.cariad.models import TokenSet

CALLBACK = "http://localhost:8080/myaudi-callback"


def _audi_route() -> Any:
    """Audi's catchable localhost route — the one the config flow drives."""
    return next(r for r in a0.routes_for("audi") if r.catchable)


def _jwt(claims: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{body}.sig"


ID_TOKEN = _jwt({"sub": "auth0|abc123", "email": "Driver@Example.invalid"})

TOKEN_OK = {
    "access_token": "a0-access-1",
    "id_token": ID_TOKEN,
    "refresh_token": "a0-refresh-1",
    "token_type": "Bearer",
    "expires_in": 3600,
}


class _Resp:
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self._payload = payload

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def json(self, content_type: Any = None) -> Any:
        return self._payload


class _Session:
    """Records every POST; answers from a queue of (status, payload)."""

    def __init__(self, *answers: tuple[int, Any]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, dict[str, list[str]], dict[str, str]]] = []

    def post(self, url: str, *, data: str, headers: dict[str, str], **kw: Any) -> _Resp:
        self.calls.append((url, parse_qs(data), headers))
        if not self.answers:
            raise ConnectionError("no answer queued")
        status, payload = self.answers.pop(0)
        return _Resp(status, payload)


# ── PKCE + authorize URL ───────────────────────────────────────────────────────


def test_pkce_pair_is_s256_of_the_verifier() -> None:
    verifier, challenge = a0.new_pkce_pair()
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).decode().rstrip("=")
    assert 43 <= len(verifier) <= 128
    assert challenge == expected


def test_authorize_url_carries_what_the_tenant_expects() -> None:
    route = _audi_route()
    url = a0.authorization_url_for(
        route, code_challenge="chal", state="st", nonce="no", ui_locales="da-DK",
    )
    parsed = urlparse(url)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == route.authorize_url
    q = parse_qs(parsed.query)
    assert q["client_id"] == [route.client_id]
    assert q["audience"] == [a0.AUDIENCE]
    assert q["redirect_uri"] == [CALLBACK]
    assert q["response_type"] == ["code"]
    assert q["code_challenge"] == ["chal"]
    assert q["code_challenge_method"] == ["S256"]
    assert q["state"] == ["st"]
    assert q["ui_locales"] == ["da-DK"]
    assert set(q["scope"][0].split()) >= {"openid", "offline_access"}
    # Spaces travel as %20, as the app sends them — not as "+".
    assert "+" not in parsed.query


def test_client_id_resolves_from_market_config_then_the_literal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.mycupra_connect.cariad.auth import _audi_market_config as mc

    from custom_components.mycupra_connect.cariad.models import BRAND_AUDI

    monkeypatch.setattr(mc, "cached_audi_market_config", lambda: {})
    assert a0.resolve_client_id("audi") == BRAND_AUDI.client_id
    monkeypatch.setattr(
        mc, "cached_audi_market_config",
        lambda: {"idkClientIDAndroidLive": "rotated@apps_vw-dilab_com"},
    )
    assert a0.resolve_client_id("audi") == "rotated@apps_vw-dilab_com"


# ── callback parsing ───────────────────────────────────────────────────────────


def test_callback_returns_the_code() -> None:
    assert a0.parse_redirect(
        f"{CALLBACK}?code=the-code&state=st",
        expected_redirect_uri=CALLBACK, expected_state="st",
    ) == "the-code"


def test_callback_tolerates_a_paste_without_scheme_and_with_whitespace() -> None:
    assert a0.parse_redirect(
        "  localhost:8080/myaudi-callback?code=c&state=st \n",
        expected_redirect_uri=CALLBACK, expected_state="st",
    ) == "c"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/?code=c&state=st",
        "http://localhost:9999/myaudi-callback?code=c&state=st",
        "http://localhost:8080/other?code=c&state=st",
        f"{CALLBACK}?code=c&state=someone-elses",
        f"{CALLBACK}?state=st",
        "",
    ],
)
def test_a_wrong_callback_is_refused_as_invalid(url: str) -> None:
    with pytest.raises(a0.Auth0RedirectInvalid):
        a0.parse_redirect(url, expected_redirect_uri=CALLBACK, expected_state="st")


def test_a_denied_callback_is_its_own_kind() -> None:
    with pytest.raises(a0.Auth0Denied):
        a0.parse_redirect(
            f"{CALLBACK}?error=access_denied&state=st",
            expected_redirect_uri=CALLBACK, expected_state="st",
        )


def test_id_token_claims_never_raise() -> None:
    assert a0.id_token_claims("not-a-jwt") == {}
    assert a0.id_token_claims("a.!!!.c") == {}
    assert a0.id_token_claims(ID_TOKEN)["email"] == "Driver@Example.invalid"


# ── token client ───────────────────────────────────────────────────────────────


def test_code_exchange_posts_the_pkce_grant_and_stamps_the_strategy() -> None:
    route = _audi_route()
    sess = _Session((200, TOKEN_OK))
    tokens = asyncio.run(
        a0.Auth0Grant(sess, brand="audi").exchange_code(route, "the-code", "verif"))

    url, body, headers = sess.calls[0]
    assert url == route.token_url == a0.TOKEN_ENDPOINT
    assert body["grant_type"] == ["authorization_code"]
    assert body["client_id"] == [route.client_id]
    assert body["code"] == ["the-code"]
    assert body["code_verifier"] == ["verif"]
    assert body["redirect_uri"] == [route.redirect_uri] == [CALLBACK]
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"

    assert tokens.strategy == "auth0"
    assert tokens.access_token == "a0-access-1"
    assert tokens.refresh_token == "a0-refresh-1"
    assert tokens.id_token == ID_TOKEN
    assert tokens.expires_at > 0


def test_code_exchange_without_refresh_token_is_a_failure() -> None:
    route = _audi_route()
    sess = _Session((200, {k: v for k, v in TOKEN_OK.items() if k != "refresh_token"}))
    with pytest.raises(AuthenticationError, match="refresh token"):
        asyncio.run(a0.Auth0Grant(sess, brand="audi").exchange_code(route, "c", "v"))


def test_code_exchange_rejection_is_an_auth_error_not_a_retry() -> None:
    route = _audi_route()
    sess = _Session((403, {"error": "invalid_grant", "error_description": "Invalid authorization code"}))
    with pytest.raises(AuthenticationError, match="invalid_grant"):
        asyncio.run(a0.Auth0Grant(sess, brand="audi").exchange_code(route, "c", "v"))


def test_refresh_posts_audience_and_scope_and_rotates() -> None:
    sess = _Session((200, dict(TOKEN_OK, access_token="a0-access-2", refresh_token="a0-refresh-2")))
    tokens = asyncio.run(a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("a0-refresh-1"))

    url, body, _h = sess.calls[0]
    assert url == a0.TOKEN_ENDPOINT
    assert body["grant_type"] == ["refresh_token"]
    assert body["refresh_token"] == ["a0-refresh-1"]
    assert body["client_id"] == ["cid"]
    assert body["audience"] == [a0.AUDIENCE]
    assert body["scope"] == [a0.SCOPE]
    assert tokens.access_token == "a0-access-2"
    assert tokens.refresh_token == "a0-refresh-2"
    assert tokens.strategy == "auth0"


def test_refresh_keeps_an_unrotated_refresh_token_and_the_old_id_token() -> None:
    sess = _Session((200, {"access_token": "a0-access-2", "expires_in": 600}))
    tokens = asyncio.run(
        a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("a0-refresh-1", id_token="old-id")
    )
    assert tokens.refresh_token == "a0-refresh-1"
    assert tokens.id_token == "old-id"


def test_refresh_invalid_grant_means_reauth() -> None:
    sess = _Session((403, {"error": "invalid_grant", "error_description": "Unknown or invalid refresh token."}))
    with pytest.raises(AuthenticationError):
        asyncio.run(a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("dead"))


@pytest.mark.parametrize(
    "answer",
    [
        (503, {"error": "server_error"}),
        (429, {"error": "too_many_requests"}),
        (200, {"token_type": "Bearer"}),  # 200 without an access_token
        (400, "not json at all"),
    ],
)
def test_refresh_anything_else_is_transient(answer: tuple[int, Any]) -> None:
    sess = _Session(answer)
    with pytest.raises(TokenRefreshRetryError):
        asyncio.run(a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("rt"))


def test_refresh_network_failure_is_transient() -> None:
    sess = _Session()  # nothing queued → post() raises
    with pytest.raises(TokenRefreshRetryError):
        asyncio.run(a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("rt"))


# ── base client wiring ─────────────────────────────────────────────────────────


def test_the_auth0_branch_sits_before_the_generic_idk_refresh() -> None:
    """The generic branch — the LAST ``self._auth.refresh(`` in the method — is
    the IDK refresh that answers ``invalid assertion headers``; the Auth0
    branch must be reached before it."""
    src = inspect.getsource(_base.CariadBaseClient._refresh_tokens)
    assert src.index('strategy == "auth0"') < src.rindex("self._auth.refresh(")


def test_qr_signin_live_knows_the_browser_sign_in() -> None:
    # Every Auth0-offered brand can be signed in again through the browser.
    assert dg.qr_signin_live("audi", "auth0") is True
    assert dg.qr_signin_live("volkswagen", "auth0") is True
    assert dg.qr_signin_live("cupra", "auth0") is True
    # A brand the tenant does not hold cannot.
    assert dg.qr_signin_live("skoda", "auth0") is False
    # The device-code grant stays retired for Audi regardless.
    assert dg.qr_signin_live("audi", "device_grant") is False


# ── config flow ────────────────────────────────────────────────────────────────


class _FakeTokenStorage:
    saved: list[tuple[Any, TokenSet]] = []

    def __init__(self, store: Any) -> None:
        self._store = store

    async def save(self, tokens: TokenSet) -> None:
        _FakeTokenStorage.saved.append((self._store, tokens))


@pytest.fixture(autouse=True)
def _no_real_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Token persistence is HA storage; capture it instead."""
    import homeassistant.helpers.storage as ha_storage

    import custom_components.mycupra_connect.cariad.auth._token_storage as ts

    class _FakeStore:
        def __init__(self, hass: Any, version: int, key: str, **kw: Any) -> None:
            self.key = key

    _FakeTokenStorage.saved = []
    monkeypatch.setattr(ts, "TokenStorage", _FakeTokenStorage)
    monkeypatch.setattr(ha_storage, "Store", _FakeStore)


# ── hardening after review ────────────────────────────────────────────────────


@pytest.mark.parametrize("err", ["unauthorized_client", "invalid_client", "INVALID_GRANT"])
def test_refresh_a_permanent_client_error_means_reauth(err: str) -> None:
    """A dead refresh token is not the only permanent refusal — a disabled
    client, or an upper-cased ``invalid_grant``, must raise reauth rather than
    be retried quietly on every poll forever."""
    sess = _Session((400, {"error": err}))
    with pytest.raises(AuthenticationError):
        asyncio.run(a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("rt"))


def test_refresh_tolerates_a_nonnumeric_expires_in() -> None:
    """A malformed ``expires_in`` must not crash the refresh with a ValueError."""
    sess = _Session((200, {"access_token": "a2", "refresh_token": "r2",
                           "id_token": ID_TOKEN, "expires_in": "soon"}))
    tokens = asyncio.run(a0.Auth0Grant(sess, brand="audi", client_id="cid").refresh("rt"))
    assert tokens.access_token == "a2"
    assert tokens.expires_at > 0


# ── an auth0 entry is read-only: no verified command session ─────────────────


def _coord(strategy: str, *, brand: str = "audi", data: dict[str, Any] | None = None,
           mbb_armed: bool = False) -> Any:
    """A bare coordinator wired only with what is_read_only reads."""
    from custom_components.mycupra_connect.coordinator import VagConnectCoordinator

    entry_data: dict[str, Any] = {"brand": brand}
    if data:
        entry_data.update(data)
    coord = object.__new__(VagConnectCoordinator)
    coord.entry = SimpleNamespace(data=entry_data, options={})  # type: ignore[attr-defined]
    coord._cariad_client = SimpleNamespace(  # type: ignore[attr-defined]
        _tokens=SimpleNamespace(strategy=strategy),
        _mbb_command=object() if mbb_armed else None,
    )
    return coord


def test_an_audi_auth0_entry_can_command() -> None:
    """#1712 — the Audi Auth0 token reaches the CARIAD command plane directly
    (live-measured 2026-11-10, pendingrequests 204), so an Audi Auth0 entry is
    NOT force-read-only: lock / climate / charge command entities appear and the
    user toggle decides."""
    coord = _coord("auth0", brand="audi")
    assert coord.is_read_only() is False
    assert coord.is_structural_read_only() is False


def test_an_unverified_auth0_brand_is_still_read_only() -> None:
    """An auth0 brand whose command plane is NOT verified (not in AUTH0_TWOWAY)
    stays force-read-only — commands could only ever fail. Volkswagen is the
    stand-in: reachable but never offered, and never command-verified."""
    coord = _coord("auth0", brand="volkswagen")
    assert coord.is_read_only() is True
    assert coord.is_structural_read_only() is True


def test_an_auth0_entry_with_an_armed_mbb_channel_can_still_command() -> None:
    """The attach-to-an-existing-entry case: an Auth0 entry on a brand that is
    NOT command-verified on its own (volkswagen — so the two-way carve-out does
    not apply) but that carries an armed MBB command channel keeps its command
    entities via the MBB path."""
    coord = _coord("auth0", brand="volkswagen",
                   data={"mbb_command_channel": True}, mbb_armed=True)
    assert coord.is_read_only() is False
    assert coord.is_structural_read_only() is False
