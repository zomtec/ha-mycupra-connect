# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1009 — the vehicle-signal service exposes duration and horn.

The manufacturer app's signal screen offers both, and the wire contract already
carried them: the CARIAD ``HonkAndFlashParameters$Mode`` enum has exactly
HONK_AND_FLASH and FLASH_ONLY, and ``duration_s`` is plain seconds (both read
out of the decompiled app when the endpoint was first grounded). Skoda's own
DTO carries the same two-value mode but no duration.

Those two are the names of the enum CONSTANTS. On the wire the apps send the
serial names ``honkandflash`` and ``flash``: the enum serializer of myAudi
5.6.0 and of We Connect 4.2.1 is built with exactly those two (and accepts
``honkflash`` as a second spelling when reading). The constant names were
sent here until an Audi S6 (C8) answered them with ``invalidPayload``.

Nothing is invented here: a brand whose values are not grounded accepts the
arguments and ignores them, exactly as it already does for latitude/longitude.
Omitting both reproduces the previous fixed 10-second lights-only signal.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock


from custom_components.mycupra_connect.cariad.api.vw_eu import VWEUClient

def _vw() -> tuple[VWEUClient, AsyncMock]:
    c = VWEUClient.__new__(VWEUClient)
    c._mbb_command_target = lambda: None  # type: ignore[method-assign]
    post = AsyncMock()
    c._post_command = post  # type: ignore[method-assign]
    return c, post


class TestVolkswagenAudi:
    def test_default_is_the_previous_behaviour(self) -> None:
        c, post = _vw()
        asyncio.run(c.command_flash("VIN"))
        assert post.await_args.kwargs["json"] == {
            "mode": "flash", "duration_s": 10
        }

    def test_horn_uses_the_grounded_enum_value(self) -> None:
        c, post = _vw()
        asyncio.run(c.command_flash("VIN", honk=True))
        assert post.await_args.kwargs["json"]["mode"] == "honkandflash"

    def test_duration_is_sent_as_seconds(self) -> None:
        c, post = _vw()
        asyncio.run(c.command_flash("VIN", duration_s=30))
        assert post.await_args.kwargs["json"]["duration_s"] == 30

    def test_both_together(self) -> None:
        c, post = _vw()
        asyncio.run(c.command_flash("VIN", duration_s=20, honk=True))
        assert post.await_args.kwargs["json"] == {
            "mode": "honkandflash", "duration_s": 20
        }


class TestWiring:

    def test_service_is_registered_with_the_new_schema(self) -> None:
        import pathlib

        src = (
            pathlib.Path(__file__).resolve().parents[1]
            / "custom_components/mycupra_connect/__init__.py"
        ).read_text(encoding="utf-8")
        assert "SERVICE_FLASH_SCHEMA" in src
        assert '"flash_lights",                   _handle_flash,               SERVICE_FLASH_SCHEMA' in src

    def test_service_is_documented(self) -> None:
        import pathlib

        import yaml

        doc = yaml.safe_load(
            (
                pathlib.Path(__file__).resolve().parents[1]
                / "custom_components/mycupra_connect/services.yaml"
            ).read_text(encoding="utf-8")
        )
        fields = doc["flash_lights"]["fields"]
        assert "duration_seconds" in fields
        assert "signal_type" in fields
