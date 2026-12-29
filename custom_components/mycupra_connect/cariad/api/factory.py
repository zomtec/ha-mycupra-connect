# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Factory for creating the correct brand API client."""

from __future__ import annotations

from aiohttp import ClientSession

from .base import CariadBaseClient
from .seat_cupra import SeatCupraClient
from .vw_eu import VWEUClient


class CariadClientFactory:
    """Instantiate the correct API client for a given brand."""

    @staticmethod
    def create(
        brand: str,
        session: ClientSession,
        email: str,
        password: str,
        spin: str = "",
        country: str = "us",
        ola_app_version_override: str | None = None,
        ola_user_agent_override: str | None = None,
    ) -> CariadBaseClient:
        """Return an authenticated-ready client for the given brand.

        The ``ola_*_override`` arguments only reach the SEAT/CUPRA client.
        ``None`` uses the built-in defaults from ``cariad/_ola_headers.py``.
        """
        lower = brand.lower()
        if lower == "volkswagen":
            return VWEUClient(session, email, password, spin)
        if lower in ("seat", "cupra"):
            return SeatCupraClient(
                session, lower, email, password, spin,
                ola_app_version_override=ola_app_version_override,
                ola_user_agent_override=ola_user_agent_override,
            )
        raise ValueError(
            f"Unknown brand '{brand}'. Supported: volkswagen, seat, cupra"
        )
