# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""No tracked document may point at a docs/ file that does not exist."""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DOCS_REF = re.compile(r"(?<![\w/.-])docs/[A-Za-z0-9_.\-]+\.md")


def _text_files() -> list[Path]:
    paths: list[Path] = []
    for pattern in ("*.md", ".github/**/*.md", ".github/**/*.yml", "docs/**/*.md"):
        paths.extend(_REPO_ROOT.glob(pattern))
    return sorted({p for p in paths if p.is_file()})


class TestNoDanglingDocsReferences:
    """``9e055cec`` deleted six stale docs and left the links behind."""

    def test_doc_inventory_is_non_empty(self) -> None:
        """Guard against the glob silently matching nothing."""
        names = {p.name for p in _text_files()}
        assert {"README.md", "COMPANION.md"} <= names

    def test_every_referenced_docs_file_exists(self) -> None:
        dangling: list[str] = []
        for path in _text_files():
            text = path.read_text(encoding="utf-8", errors="replace")
            for target in sorted(set(_DOCS_REF.findall(text))):
                if not (_REPO_ROOT / target).is_file():
                    dangling.append(
                        f"{path.relative_to(_REPO_ROOT).as_posix()} -> {target}"
                    )
        assert not dangling, (
            "Documents point at files that are not in the tree. Either remove "
            "the reference or point it somewhere real — do not add a stub to "
            "satisfy the link:\n" + "\n".join(dangling)
        )
