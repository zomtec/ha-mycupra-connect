"""The clients of the other brands stay removed."""

from __future__ import annotations

import json
from pathlib import Path

_MANIFEST = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "mycupra_connect"
    / "manifest.json"
)


def test_the_mqtt_library_is_not_installed_any_more() -> None:
    requirements = json.loads(_MANIFEST.read_text(encoding="utf-8"))["requirements"]
    assert not [name for name in requirements if name.startswith("aiomqtt")]
