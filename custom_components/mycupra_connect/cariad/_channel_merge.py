# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Records which read channel (ADB or relay) a value came from."""

from __future__ import annotations

from dataclasses import fields
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import VehicleData

# Identity and bookkeeping fields that are no readings.
_SKIP_FIELDS = frozenset(
    {
        "vin",
        "source_channel",
        "field_sources",
        "no_data",
        "has_battery",
        "has_combustion",
        "is_hybrid",
    }
)


def annotate_provenance(channel: str, data: VehicleData) -> VehicleData:
    """Record on *data*, in place, that every field with a value came from *channel*."""
    from .models import VehicleData

    unread = VehicleData(vin=data.vin)
    sources = {
        f.name: channel
        for f in fields(data)
        if f.name not in _SKIP_FIELDS
        and getattr(data, f.name) != getattr(unread, f.name)
    }
    data.field_sources = sources
    if sources:
        data.source_channel = channel
    return data
