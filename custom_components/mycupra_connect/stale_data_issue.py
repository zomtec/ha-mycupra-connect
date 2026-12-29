# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repair issue for a car whose data has not refreshed in a long time.

It has no fix flow, so this is not a ``repairs`` platform.
"""

from __future__ import annotations

import homeassistant.helpers.issue_registry as ir
from homeassistant.core import HomeAssistant

from ._channel_labels import channel_display_name
from .cariad._util import mask_vin
from .const import DOMAIN

# How old the car's own data-capture time may get before it is flagged. A parked,
# sleeping car legitimately goes about a day between captures, so 72 h is well
# past that. The poll keeps succeeding, this is the only signal that the data
# under it has stopped moving.
STALE_DATA_MIN_AGE_S = 72 * 3600

# The word shown for an unknown field. Home Assistant does not translate
# placeholders, so the word is picked here by UI language.
_FIELD_UNKNOWN: dict[str, str] = {
    "cs": "neznámý",
    "da": "ukendt",
    "de": "unbekannt",
    "en": "unknown",
    "es": "desconocido",
    "fi": "tuntematon",
    "fr": "inconnu",
    "it": "sconosciuto",
    "nb": "ukjent",
    "nl": "onbekend",
    "pl": "nieznany",
    "sv": "okänt",
}

# #1917 — the same word after "source" in the stale-data card. It agrees with
# the noun in front of it, which is feminine in es/fr/it/sv ("fuente", "source",
# "fonte", "källa") and neuter in pl ("źródło"), so the word above
# ("desconocido", "inconnu", …) would read as a grammar slip there.
_SOURCE_UNKNOWN: dict[str, str] = {
    "cs": "neznámý",
    "da": "ukendt",
    "de": "unbekannt",
    "en": "unknown",
    "es": "desconocida",
    "fi": "tuntematon",
    "fr": "inconnue",
    "it": "sconosciuta",
    "nb": "ukjent",
    "nl": "onbekend",
    "pl": "nieznane",
    "sv": "okänd",
}


def _ui_lang(hass: HomeAssistant) -> str:
    """Return the UI language code without region ("de-CH" -> "de"), "en" when unset."""
    return str(getattr(hass.config, "language", "") or "en").lower().split("-")[0]


def _unknown_word(hass: HomeAssistant) -> str:
    """Return the word for "unknown" in the UI language (English when unsupported)."""
    return _FIELD_UNKNOWN.get(_ui_lang(hass), "unknown")


def raise_issue_stale_data(
    hass: HomeAssistant,
    entry_id: str,
    vin: str,
    *,
    masked_vin: str,
    age_hours: int,
    car: str | None = None,
    basis_field: str | None = None,
    basis_source: str | None = None,
) -> None:
    """Surface a car whose data has not refreshed in a long time (per-VIN).

    WARNING, not error: last-known values still show, it is not a hard failure —
    the car may simply be parked and asleep, or the app may have stopped updating.
    Dismissible; auto-clears the moment a fresher capture arrives. Keyed per VIN
    so a multi-car account isolates the stale one.

    #1896 (@starwarsfan) — ``car`` is how the card names the vehicle, and it is
    the same label the device page uses ("Audi Q4 e-tron"). The title used to
    carry the masked VIN alone, which on his two-car setup meant the warning
    told him something was wrong without telling him *what*: ``***022149`` is
    only recognisable to someone who has gone and looked it up. Falls back to
    the masked VIN when no label is available, which is strictly what it did
    before.

    #1917 (@InfObject, who diagnosed the 82 h ``target_soc`` case) — the card
    also says WHICH field's capture time set the age (``basis_field``) and which
    channel supplied it (``basis_source``, a channel token shown by its friendly
    name). Either one missing shows as the word for "unknown". The age and the
    rule for when the repair appears are unchanged.
    """
    # #1626 — the issue id must NOT embed the raw VIN: it is dumped verbatim in
    # config-entry diagnostics (bypassing the VIN redaction) and has leaked a full
    # VIN in a public Scout upload. Key on the masked VIN instead, and clear any
    # legacy raw-VIN issue first so a pre-fix one does not linger after the upgrade.
    ir.async_delete_issue(hass, DOMAIN, f"{entry_id}_stale_data_{vin}")
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{entry_id}_stale_data_{mask_vin(vin)}",
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="stale_data",
        translation_placeholders={
            "car": car or masked_vin,
            "vin": masked_vin,
            "age": str(age_hours),
            "field": basis_field or _unknown_word(hass),
            "source": (
                channel_display_name(basis_source.strip())
                if isinstance(basis_source, str) and basis_source.strip()
                else _SOURCE_UNKNOWN.get(_ui_lang(hass), "unknown")
            ),
        },
    )


def clear_stale_data_issue(hass: HomeAssistant, entry_id: str, vin: str) -> None:
    """Clear the per-VIN stale-data repair once a fresher capture arrives.

    Deletes both the masked-VIN id (#1626) and the legacy raw-VIN id, so a repair
    raised before the upgrade is cleared too (delete is idempotent).
    """
    ir.async_delete_issue(hass, DOMAIN, f"{entry_id}_stale_data_{mask_vin(vin)}")
    ir.async_delete_issue(hass, DOMAIN, f"{entry_id}_stale_data_{vin}")
