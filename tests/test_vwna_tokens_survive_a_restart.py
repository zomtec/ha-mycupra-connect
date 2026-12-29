# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Volkswagen US and Canada: the sign-in's tokens survive a restart (#118).

#118 was "after every update the password must be entered again". v1.19.2
answered it by writing the token set to Home Assistant's storage and loading it
at setup, in the base client every European brand shares. The North America
client is not a base client, and the two hooks never reached it: the
coordinator assigned the save callback on it and nothing ever called it.

Measured before this change, with the coordinator's real setup, the real
client and the real storage: one full sign-in per setup run, no token file
after the sign-in and none after a token refresh. Every restart, every update,
every reload and every automatic setup retry walked the sign-in pages again,
and that sign-in is the step the backend rate-limits.

What is replaced here and what is not. Replaced: the HTTP session, the token
file (one dict that outlives the client, as the file on disk outlives a
restart) and the walk through the sign-in pages, which is cut down to "count
one sign-in, hand back a token set with a verifier". Real: the client, its
refresh, the token parsing, the storage, and in the last group the
coordinator's setup.

Three things ride along because storing the tokens makes them matter:

* the PKCE verifier of the sign-in is stored with the set. The token endpoint
  is said to bind a refresh to it, so a stored set without it could not renew.
* a release from before this change cannot take a stored set for this brand:
  it calls a method the client did not have and the entry never comes up.
  Those releases discard a payload version they do not know and sign in
  instead, so this brand's file is written under a version of its own.
* the verifier is registered for masking in the diagnostics download, next to
  the tokens it travels with.
"""
from __future__ import annotations

import base64
import copy
import json
from typing import Any

import pytest

from custom_components.mycupra_connect.cariad.auth._token_storage import TokenStorage
from custom_components.mycupra_connect.cariad.models import TokenSet

_SUB = "00000000-0000-4000-8000-000000000001"  # synthetic account id
_KEY = "mycupra_connect_tokens_test"


def _jwt(claims: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"e30.{body}.sig"


# ── the token file ───────────────────────────────────────────────────────────
class _Store:
    """Home Assistant's Store, reduced to the three calls the storage makes.

    ``files`` is the disk: it is handed in, so a second client built later reads
    what the first one wrote.
    """

    files: dict[str, Any] = {}

    def __init__(self, hass: Any, version: int, key: str, *a: Any, **k: Any) -> None:
        self.key = key

    async def async_load(self) -> Any:
        return copy.deepcopy(self.files.get(self.key))

    async def async_save(self, data: Any) -> None:
        self.files[self.key] = json.loads(json.dumps(data))

    async def async_remove(self) -> None:
        self.files.pop(self.key, None)

    def async_delay_save(self, *a: Any, **k: Any) -> None:
        return None


@pytest.fixture
def files() -> dict[str, Any]:
    _Store.files = {}
    return _Store.files


# ── the sign-in ──────────────────────────────────────────────────────────────
# ── 3. the storage layer ─────────────────────────────────────────────────────
async def test_the_verifier_comes_back_from_the_token_file(
    files: dict[str, Any],
) -> None:
    storage = TokenStorage(_Store(None, 1, _KEY))
    await storage.save(TokenSet(
        access_token="a", refresh_token="r", id_token="i", code_verifier="v",
    ))

    back = await storage.load()
    assert back is not None
    assert back.code_verifier == "v"


async def test_a_file_from_before_the_verifier_was_stored_still_loads(
    files: dict[str, Any],
) -> None:
    """Control, green before the change as well: every European entry has a
    file of this shape today and must keep its tokens."""
    files[_KEY] = {"version": 1, "tokens": {
        "access_token": "a", "refresh_token": "r", "id_token": "i",
        "expires_at": 0.0, "strategy": "", "auth_cookies": [],
    }}

    back = await TokenStorage(_Store(None, 1, _KEY)).load()
    assert back is not None
    assert back.refresh_token == "r"
    assert back.code_verifier == ""


# ── 4. a release from before this change must not be handed the file ─────────
def test_this_brand_writes_a_payload_version_older_releases_do_not_read() -> None:
    """Releases up to 5.3.0 accept exactly payload version 1 and discard
    anything else, which makes them sign in. That is the outcome wanted for a
    downgrade: handed a readable file, they call a method this brand's client
    did not have then, and the entry never comes up."""
    from custom_components.mycupra_connect.cariad.auth._token_storage import (
        payload_version_for_brand,
    )

    assert payload_version_for_brand("volkswagen_na") != 1


def test_every_other_brand_keeps_the_version_older_releases_read() -> None:
    """A downgrade must not cost any other brand its stored tokens. For an
    entry without a password that would be the end of the entry."""
    from custom_components.mycupra_connect.cariad.auth._token_storage import (
        payload_version_for_brand,
    )

    # ``audi_acpp`` is not in this list: its client had no way to take a
    # stored set either, see tests/test_plugandplay_tokens_survive_a_restart.py.
    for brand in ("volkswagen", "volkswagen_commercial", "audi", "skoda", "seat",
                  "cupra", "audi_na", "porsche", "bentley"):
        assert payload_version_for_brand(brand) == 1, brand


async def test_the_default_storage_still_writes_version_one(
    files: dict[str, Any],
) -> None:
    """Control: the config flow and the entry removal build the storage without
    naming a version, for brands that are not this one."""
    await TokenStorage(_Store(None, 1, _KEY)).save(
        TokenSet(access_token="a", refresh_token="r", id_token="i")
    )
    assert files[_KEY]["version"] == 1


@pytest.mark.parametrize(("version", "readable"), [
    (1, True), (2, True), (3, False), ("2", False), (None, False),
])
async def test_the_loader_reads_both_versions_and_nothing_else(
    files: dict[str, Any], version: Any, readable: bool,
) -> None:
    files[_KEY] = {"version": version, "tokens": {
        "access_token": "a", "refresh_token": "r", "id_token": "i",
        "expires_at": 0.0, "strategy": "", "auth_cookies": [],
        "code_verifier": "v",
    }}

    back = await TokenStorage(_Store(None, 1, _KEY)).load()
    assert (back is not None) is readable


# ── 5. the verifier in a diagnostics download ────────────────────────────────
def test_a_verifier_is_masked_in_a_diagnostics_download() -> None:
    """Nothing puts a token set into the download today. The tokens are
    registered for masking anyway, in case a later change does, and the
    verifier now travels with them."""
    from custom_components.mycupra_connect.diagnostics import _scrub, _scrub_raw

    payload = {
        "tokens": {"refresh_token": "plain-refresh", "code_verifier": "plain-one"},
        "auth.tokens.code_verifier": "plain-two",
        "codeVerifier": "plain-three",
    }
    for scrub in (_scrub, _scrub_raw):
        out = json.dumps(scrub(copy.deepcopy(payload)))
        for secret in ("plain-refresh", "plain-one", "plain-two", "plain-three"):
            assert secret not in out, (scrub.__name__, secret)
