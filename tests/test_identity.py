"""Tests that the integration presents itself as this project, not as the original."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
INTEGRATION_DIR = ROOT / "custom_components" / "mycupra_connect"
MANIFEST = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
HACS = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
REPOSITORY = "https://github.com/zomtec/ha-mycupra-connect"
OLD_NAMES = ("VW Group Connect", "VAG Connect")
TEXTS = [
    INTEGRATION_DIR / "strings.json",
    *sorted((INTEGRATION_DIR / "translations").glob("*.json")),
    *sorted((ROOT / "blueprints").rglob("*.yaml")),
]


def test_manifest_and_hacs_name_this_project() -> None:
    """Use the own name, owner and links."""
    assert MANIFEST["domain"] == INTEGRATION_DIR.name
    assert MANIFEST["name"] == HACS["name"] == "MyCupra Connect"
    assert MANIFEST["codeowners"] == ["@zomtec"]
    assert MANIFEST["documentation"] == f"{REPOSITORY}/blob/main/README.md"
    assert MANIFEST["issue_tracker"] == f"{REPOSITORY}/issues"


@pytest.mark.parametrize("path", TEXTS, ids=lambda path: path.name)
def test_texts_do_not_use_the_names_of_the_original(path: Path) -> None:
    """ATTRIBUTION.md does not allow a fork to present itself under these names."""
    text = path.read_text(encoding="utf-8")
    assert not [name for name in OLD_NAMES if name in text]


def test_code_does_not_use_the_names_of_the_original() -> None:
    """Cover log messages and titles, only two comments name the original."""
    credits = {"cariad/auth/_token_storage.py", "spritmonitor.py"}
    offenders = [
        name
        for path in INTEGRATION_DIR.rglob("*.py")
        if (name := path.relative_to(INTEGRATION_DIR).as_posix()) not in credits
        and any(old in path.read_text(encoding="utf-8") for old in OLD_NAMES)
    ]
    assert offenders == []


def test_no_reports_or_downloads_go_to_the_original() -> None:
    """Send reports to this repository and load nothing from the original."""
    offenders = [
        str(path.relative_to(ROOT))
        for path in INTEGRATION_DIR.rglob("*.py")
        for text in [path.read_text(encoding="utf-8")]
        if "its-me-prash/vag-connect-ha/issues/new" in text
        or "its-me-prash/vwgroup-connect-ha/issues/new" in text
        or "its-me-prash/vwgroup-connect-ha/issues/923" in text
        or "raw.githubusercontent.com" in text
    ]
    assert offenders == []


def test_readme_credits_the_original() -> None:
    """Keep the attribution that ATTRIBUTION.md requires."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "**VW Group Connect** (`vag_connect`) by **@its-me-prash**" in readme
    assert "https://github.com/its-me-prash/vwgroup-connect-ha" in readme
