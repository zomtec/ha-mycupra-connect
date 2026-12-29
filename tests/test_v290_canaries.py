# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pin that every provenance canary is referenced from its anchor file.

The canary system depends on the canary value being grep-able in the
target file. If a refactor moves the anchor or renames the constant,
the canary stops travelling with ports. This test catches that drift.
"""

from __future__ import annotations

from pathlib import Path


_ROOT = Path(__file__).resolve().parent.parent
_PKG = _ROOT / "custom_components" / "mycupra_connect"


def test_watchdog_carries_canary() -> None:
    text = (_PKG / "coordinator.py").read_text(encoding="utf-8")
    assert "watchdog_silentauth_provenance_n2vpw9c3_2026" in text
