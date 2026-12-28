"""Tests that the release workflow, hacs.json and manifest.json fit together."""

import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
INTEGRATION_DIR = ROOT / "custom_components" / "mycupra_connect"
HACS = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
WORKFLOW = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")


def test_repository_carries_no_version() -> None:
    """Leave the version to the release workflow."""
    assert MANIFEST["version"] == "0.0.0"


def test_hacs_installs_the_asset_of_the_workflow() -> None:
    """Point HACS to the ZIP that the workflow attaches to the release."""
    assert HACS["zip_release"] is True
    assert HACS["filename"] == f"{MANIFEST['domain']}.zip"
    assert f'gh release create "$RELEASE_TAG" {HACS["filename"]}' in WORKFLOW


def test_zip_contains_hacs_json_and_license_files() -> None:
    """Package the files that installation and license require."""
    files = ["hacs.json", "LICENSE", "NOTICE", "NOTICE.md", "ATTRIBUTION.md"]
    assert f"zip {HACS['filename']} {' '.join(files)}\n" in WORKFLOW
    assert all((ROOT / name).is_file() for name in files)
