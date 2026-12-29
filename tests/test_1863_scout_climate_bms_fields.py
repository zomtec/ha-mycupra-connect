# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1863 (Scout, @Massen88, VW ID.4 Pro on mycupra_connect 5.0.0) — six leaves.

All six were already in the official dictionary this integration ships, and all
six carried ``"unit": null, "type": null`` there. The Scout report is what made
them mappable: a real car supplied the unit tokens VW's own catalogue omits —
``"65.5 Unit_PerCent"`` and ``"0.0 Unit_Watt"``.

Two of the six are traps, and both are documented as such by the catalogue
itself rather than guessed at here:

* ``BMS_Ladevorgang_aktiv`` — "Signal bleibt nach Kl.15 ein aktiv, bis
  ESP_Stillstandsflag geloescht". It LATCHES: it stays active after
  ignition-on until the standstill flag clears, so it reads active when nothing
  is charging. It must therefore never reach ``charging_state``, which the
  brand channels own. A user automation on "charging" that fired every time the
  car was parked would be the consequence.
* ``BCM1_FStatus_Aussentemp_ungef`` — the name reads like a temperature and the
  value is ``"iO "``. It is the FAULT STATUS of the outside-temperature sensor
  (``Fehlerstatus fuer Aussentemperatur``), and specifically of the same
  ``Klima_Sensor_02`` module one of the three outside-temperature paths already
  reads. Published as a status, never as a number.

The third thing these samples teach: the portal ships these enum strings with a
trailing space. Unstripped, the state is ``"inaktiv "`` and every comparison a
user writes against ``inaktiv`` fails.
"""
from __future__ import annotations

import json
from pathlib import Path


_ROOT = Path(__file__).resolve().parent.parent
_PKG = _ROOT / "custom_components" / "mycupra_connect"
_KEYS = (
    "climate_humidity_pct",
    "climate_power_w",
    "hv_dc_charging_profile",
    "hv_battery_warning",
    "hv_charging_signal_active",
    "outside_temp_sensor_status",
)


# ── the entity chain, which is where a half-done field shows up ──────────────
def test_every_field_has_an_entity_and_is_portal_gated() -> None:
    """Three separate places have to agree or the field is invisible, or worse,
    appears as a phantom on cars that never report it."""
    src = (_PKG / "sensor.py").read_text(encoding="utf-8")
    for key in _KEYS:
        assert f'key="{key}"' in src, f"{key} has no sensor description"
        assert f'data_key="{key}"' in src, f"{key} is not wired to the data key"
        assert f'translation_key="{key}"' in src, f"{key} has no translation key"
        assert f'    "{key}",' in src, (
            f"{key} is not in the portal-gated list, so it would surface as a "
            "phantom entity on cars whose feed does not carry it"
        )


def test_every_field_is_named_in_english_and_in_all_twelve_languages() -> None:
    """A missing translation shows the raw key in the UI, which is the kind of
    thing that ships because nothing fails."""
    files = [_PKG / "strings.json"] + sorted(
        (_PKG / "translations").glob("*.json")
    )
    assert len(files) == 13, f"expected strings.json + 12 translations, got {len(files)}"
    for path in files:
        section = json.loads(path.read_text(encoding="utf-8"))["entity"]["sensor"]
        for key in _KEYS:
            assert key in section, f"{path.name} is missing {key}"
            name = section[key].get("name", "")
            assert name, f"{path.name}: {key} has an empty name"
            assert name != key, f"{path.name}: {key} was left as the raw key"


def test_the_translations_are_translated_and_not_copies_of_english() -> None:
    """The project's own bar: every other entity is in real local vocabulary.
    Checked against the languages where every one of these six genuinely
    differs from English, so the test cannot pass on a copy-paste.
    """
    en = json.loads((_PKG / "strings.json").read_text(encoding="utf-8"))
    en_names = {k: en["entity"]["sensor"][k]["name"] for k in _KEYS}
    for lang in ("de", "fr", "es", "it", "nl", "pl", "cs", "fi"):
        path = _PKG / "translations" / f"{lang}.json"
        section = json.loads(path.read_text(encoding="utf-8"))["entity"]["sensor"]
        for key in _KEYS:
            assert section[key]["name"] != en_names[key], (
                f"{lang}.json: {key} is still the English string"
            )
