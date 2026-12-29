# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v4.7.7 (#1337) — Porsche token persistence so the captcha is a first-setup
event, not a per-restart one.

The Porsche captcha lives ONLY on the interactive login (/u/login/identifier);
the /oauth/token refresh is never captcha-gated. So if a solved-captcha login's
refresh token is persisted and reused across restarts, the interactive login
(and its captcha) essentially never re-runs. These tests cover the PorscheClient
persistence hooks (save/restore/emit) and the config-flow token bridge.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.mycupra_connect.cariad.api.porsche import PorscheClient
from custom_components.mycupra_connect.cariad.models import TokenSet

def _bare_client() -> PorscheClient:
    c = PorscheClient.__new__(PorscheClient)  # skip __init__/network
    c._tokens = None
    c.on_tokens_changed = None
    return c


# ── set_persisted_tokens: restore only a usable (refreshable) token ────────────
def test_restore_only_with_refresh_token() -> None:
    c = _bare_client()
    c.set_persisted_tokens(
        TokenSet(access_token="a", refresh_token="r", id_token="i", expires_at=123)
    )
    assert c._tokens is not None and c._tokens.refresh_token == "r"


def test_restore_ignores_none_and_refreshless() -> None:
    c = _bare_client()
    c.set_persisted_tokens(None)
    assert c._tokens is None
    c.set_persisted_tokens(TokenSet(access_token="a", refresh_token="", id_token="i"))
    assert c._tokens is None  # no refresh token → not reusable → ignored


# ── _emit_tokens: tags strategy, calls the save hook, fail-soft ────────────────
@pytest.mark.asyncio
async def test_emit_tags_strategy_and_calls_hook() -> None:
    c = _bare_client()
    c._tokens = TokenSet(access_token="a", refresh_token="r", id_token="i")
    seen: list[TokenSet] = []
    async def _save(ts: TokenSet) -> None:
        seen.append(ts)
    c.on_tokens_changed = _save
    await c._emit_tokens()
    assert len(seen) == 1
    assert seen[0].strategy == "porsche"  # tagged so it is not treated as portal


@pytest.mark.asyncio
async def test_emit_noop_without_hook_or_tokens() -> None:
    c = _bare_client()
    await c._emit_tokens()  # no tokens, no hook → no crash
    c._tokens = TokenSet(access_token="a", refresh_token="r", id_token="i")
    await c._emit_tokens()  # no hook → no crash


@pytest.mark.asyncio
async def test_emit_is_failsoft_when_hook_raises() -> None:
    c = _bare_client()
    c._tokens = TokenSet(access_token="a", refresh_token="r", id_token="i")
    async def _boom(ts: TokenSet) -> None:
        raise RuntimeError("storage down")
    c.on_tokens_changed = _boom
    await c._emit_tokens()  # must NOT propagate — persistence is best-effort


# ── authenticate() emits, so the coordinator's save hook persists it ───────────
@pytest.mark.asyncio
async def test_authenticate_emits_for_persistence() -> None:
    c = _bare_client()
    c._email = "e@x.com"
    c._password = "pw"
    c._auth = MagicMock()
    c._auth.authenticate = AsyncMock(return_value=TokenSet(
        access_token="AA", refresh_token="RR", id_token="II", expires_at=999))
    seen: list[TokenSet] = []
    async def _save(ts: TokenSet) -> None:
        seen.append(ts)
    c.on_tokens_changed = _save
    await c.authenticate()
    assert c._tokens is not None and c._tokens.refresh_token == "RR"
    assert seen and seen[-1].refresh_token == "RR" and seen[-1].strategy == "porsche"
