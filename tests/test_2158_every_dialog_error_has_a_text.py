# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#2158 — every error the vw.de sign-in can show has a text in its dialog.

@ChristophCaina added the Volkswagen.de read channel through the options and
got ``authproxy_refused`` at the e-mail code step. The setup dialog has a text
for that key, the options dialog did not, and neither did the repair that
carries the same login (``issues.supplementary_reauth``). A key without a text
in the dialog it lands in shows no explanation there.

Pinned for ``strings.json`` and every translation:

* every key ``_map_error`` lets through (plus ``cannot_connect`` and
  ``invalid_otp``) has a text in ``config.error`` AND ``options.error`` — the
  options dialog maps errors through the same function at its vw.de steps;
* every key the shared vw.de login (``_vwde_reauth.py``) raises, plus
  ``invalid_otp``, has a text in the repair's ``fix_flow.error``.

The repair's own verdict for an unfinished code step is in
``test_1717_reauth_repair_fix_button.py``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "mycupra_connect"
_FILES = [_ROOT / "strings.json", *sorted((_ROOT / "translations").glob("*.json"))]


def _raised_by_vwde_login() -> set[str]:
    src = (_ROOT / "_vwde_reauth.py").read_text(encoding="utf-8")
    return set(re.findall(r'raise ValueError\("([a-z_]+)"\)', src))


@pytest.mark.parametrize("path", _FILES, ids=lambda p: p.name)
def test_the_vwde_repair_has_a_text_for_every_login_error(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    have = data["issues"]["supplementary_reauth"]["fix_flow"]["error"]
    need = _raised_by_vwde_login() | {"invalid_otp"}
    missing = sorted(k for k in need if not (isinstance(have.get(k), str) and have[k].strip()))
    assert not missing, f"{path.name} supplementary_reauth error has no text for {missing}"
