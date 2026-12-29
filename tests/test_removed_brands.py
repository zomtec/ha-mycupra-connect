"""The clients of the other brands stay removed."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.mycupra_connect.cariad import BRANDS, CariadClientFactory

_MANIFEST = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "mycupra_connect"
    / "manifest.json"
)


def test_the_registry_only_knows_the_remaining_clients() -> None:
    assert set(BRANDS) == {"volkswagen", "seat", "cupra"}


@pytest.mark.parametrize(
    "brand",
    [
        "skoda",
        "skoda_official",
        "porsche",
        "audi",
        "audi_na",
        "audi_acpp",
        "volkswagen_na",
        "volkswagen_commercial",
        "bentley",
    ],
)
def test_a_removed_brand_has_no_client(brand: str) -> None:
    with pytest.raises(ValueError, match="Unknown brand"):
        CariadClientFactory.create(brand, MagicMock(), "user", "pw")


def test_the_mqtt_library_is_not_installed_any_more() -> None:
    requirements = json.loads(_MANIFEST.read_text(encoding="utf-8"))["requirements"]
    assert not [name for name in requirements if name.startswith("aiomqtt")]
