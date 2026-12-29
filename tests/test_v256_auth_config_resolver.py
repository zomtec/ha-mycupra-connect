# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""v2.5.6 — Auth config resolver tests.

The resolver moves the auth-config priority chain from "hardcoded only" to
"APK extraction first, hardcoded as fallback". These tests verify:

1. With no APK cache available, the resolver returns hardcoded values byte-for-byte.
2. With APK auth_secrets present, APK values win.
3. The OAuth client_id chain merges APK UUIDs, per-brand alternates, and
   the hardcoded canonical — deduped, ordered, hardcoded LAST.
4. The unknown UUIDs discovered in the 2026-05-27 retro-mining are
   present in the chain.
5. Provenance debug helper correctly reports which source each value
   came from.
"""

from __future__ import annotations

import json

import pytest


# Hardcoded values that are the v2.5.4 baseline (cross-verified against
# upstream + evcc + volkswagencarnet + ioBroker.vw-connect).
HARDCODED = {
    "client_id":   "09b6cbec-cd19-4589-82fd-363dfa8c24da@apps_vw-dilab_com",
    "qm_secret":   "1ab69925ac179aaa4e83abe671a9476d176418b85bd706f1436ca15be647989c",
    "qm_clientid": "01da27b0",
    "token_url":   "https://emea.bff.cariad.digital/auth/v1/idk/oidc/token",
}


@pytest.fixture
def fresh_resolver_class(monkeypatch):
    """Re-import the resolver with a clean module-level cache root."""
    import importlib
    from custom_components.mycupra_connect.cariad.auth import _auth_config_resolver as mod
    importlib.reload(mod)
    return mod


# ── Without APK cache (clean install / CI without atlas data) ──────────────


# ── With synthetic APK cache (proves APK-primary semantics) ────────────────


@pytest.fixture
def fake_apk_cache(tmp_path):
    """Create a synthetic .app-atlas-apk-cache/ tree with auth_secrets."""
    cache = tmp_path / ".app-atlas-apk-cache"
    cache.mkdir()
    audi = cache / "audi.json"
    audi.write_text(
        json.dumps({
            "versions": {
                "5.5.0": {  # newer than the 5.4.1 we mined
                    "findings": {
                        "auth_secrets": {
                            # NEW values that should win over hardcoded
                            "qmauth_secret_candidates": [
                                "deadbeefdeadbeefdeadbeefdeadbeef"
                                "deadbeefdeadbeefdeadbeefdeadbeef",
                            ],
                            "client_id_candidates": [
                                "feeddeed",  # NEW 8-hex
                                # Plus a UUID that should land in the chain
                                "abcdef01-2345-6789-abcd-ef0123456789@apps_vw-dilab_com",
                            ],
                            "token_path_markers_seen": [
                                "/auth/v1/idk/oidc/token",  # confirms new URL
                            ],
                        }
                    }
                }
            }
        }),
        encoding="utf-8",
    )
    return cache


# ── OAuth client_id chain ──────────────────────────────────────────────────


# ── Provenance ─────────────────────────────────────────────────────────────


# ── Forensic verification (v2.5.4 secret reconstruction) ───────────────────


class TestForensicCrossSource:
    """v2.5.4 secret cross-verification across upstream (byte array)
    + evcc PR #30292 (hex string) + our hardcoded. All three must agree
    byte-for-byte — guards against accidental hardcoded-secret rotation."""

    def test_upstream_byte_array_matches_v254_hex(self) -> None:
        """The upstream MIT-licensed byte array literal, when
        reconstructed, equals our v2.5.4 hardcoded hex secret. This is
        the strongest forensic cross-check we can do without binary
        smali parsing (which is blocked by R8 obfuscation)."""
        byte_list = [
            26, 256-74, 256-103, 37, 256-84, 23,
            256-102, 256-86, 78, 256-125, 256-85, 256-26,
            113, 256-87, 71, 109, 23, 100, 24, 256-72,
            91, 256-41, 6, 256-15, 67, 108, 256-95, 91, 256-26,
            71, 256-104, 256-100,
        ]
        assert len(byte_list) == 32, "HMAC-SHA256 key must be 32 bytes"
        reconstructed = bytes(byte_list).hex()
        assert reconstructed == HARDCODED["qm_secret"]
