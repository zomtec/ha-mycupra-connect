# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audi connect plug&play: the sign-in's tokens survive a restart (#118).

#118 was "after every update the password must be entered again". v1.19.2
answered it by writing the token set to Home Assistant's storage and loading it
at setup, in the base client every European brand shares. The plug&play cloud
client is not a base client, and the two hooks never reached it: the
coordinator assigned the save callback on it and nothing ever called it.

Measured before this change, with the coordinator's real setup, the real
client and the real storage: one full sign-in per setup run, no token file
after the sign-in and none after a token refresh. And a token file that was
already there, left by the brand the entry had before it was switched to
plug&play in Reconfigure, stopped the entry for good: the coordinator handed
the loaded set to a method this client did not have.

What is replaced here and what is not. Replaced: the HTTP session, the files
(one dict that outlives the client, as the files on disk outlive a restart)
and the walk through the sign-in pages, which is cut down to "count one
sign-in, hand back a token set". Real: the client, its refresh, the token
parsing, the storage, and in the last group the coordinator's setup.

Storing the tokens brings four cases with it, and each has its tests below:

* a stored session the server no longer takes must cost one sign-in, not the
  entry. The vehicle list used to come back empty on a refused session, which
  setup read as "no cars", and every later start met the same file.
* a set another brand's client stored is not this client's to use.
* the storage keeps a set only if it has an id_token, and a refresh answer
  may leave it out. The one from the sign-in is carried over.
* a release from before this change cannot take a stored set for this brand,
  so this brand's file is written under a version those releases discard.
"""
from __future__ import annotations

import base64
import copy
import json
from typing import Any

import pytest

from custom_components.mycupra_connect.cariad.auth._token_storage import (
    payload_version_for_brand,
)
from custom_components.mycupra_connect.cariad.auth.idk import IDKAuth
from custom_components.mycupra_connect.cariad.models import TokenSet

_SUB = "00000000-0000-4000-8000-000000000001"  # synthetic account id


_BRAND = "audi_acpp"


def _jwt(claims: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"e30.{body}.sig"


# ── the files ────────────────────────────────────────────────────────────────
class _Store:
    """Home Assistant's Store, reduced to the calls the integration makes.

    ``files`` is the disk: it outlives every client and every coordinator, so
    a second start reads what the first one wrote.
    """

    files: dict[str, Any] = {}
    fail_saves_for: set[str] = set()

    def __init__(self, hass: Any, version: int, key: str, *a: Any, **k: Any) -> None:
        self.key = key

    async def async_load(self) -> Any:
        return copy.deepcopy(self.files.get(self.key))

    async def async_save(self, data: Any) -> None:
        if self.key in self.fail_saves_for:
            raise OSError("disk full")
        self.files[self.key] = json.loads(json.dumps(data, default=str))

    async def async_remove(self) -> None:
        self.files.pop(self.key, None)

    def async_delay_save(self, *a: Any, **k: Any) -> None:
        return None


@pytest.fixture
def files() -> dict[str, Any]:
    _Store.files = {}
    _Store.fail_saves_for = set()
    return _Store.files


# ── the sign-in ──────────────────────────────────────────────────────────────
class _SignIns(list[str]):
    """Every full sign-in, in order. ``with_id_token`` shapes the answer."""

    with_id_token = True


@pytest.fixture(autouse=True)
def signins(monkeypatch: pytest.MonkeyPatch) -> _SignIns:
    """The page walk itself is not under test, and must never run for real."""
    seen = _SignIns()

    async def _signin(self: Any, email: str, password: str, **kw: Any) -> TokenSet:
        seen.append(email)
        n = len(seen)
        return TokenSet(
            access_token=f"access-signin{n}",
            refresh_token=f"refresh-signin{n}",
            id_token=_jwt({"sub": _SUB}) if seen.with_id_token else "",
        )

    monkeypatch.setattr(IDKAuth, "authenticate", _signin)
    return seen


# ── 5. a release from before this change must not be handed the file ─────────
def test_this_brand_writes_a_payload_version_older_releases_do_not_read() -> None:
    """Releases up to 5.3.0 accept exactly payload version 1 and discard
    anything else, which makes them sign in. That is the outcome wanted for a
    downgrade: handed a readable file, they call a method this brand's client
    did not have then, and the entry never comes up."""
    assert payload_version_for_brand(_BRAND) != 1
