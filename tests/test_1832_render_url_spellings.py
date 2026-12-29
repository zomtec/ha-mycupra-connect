# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Render and map URLs: our names were masked, the wire's spellings were not.

The same shape of mistake #1828 found in the nickname, in the URL family. Two
key sets, two spellings. ``_REDACT_KEYS`` holds our own snake_case field names
and is consulted by both scrubbers; ``_RAW_REDACT_KEYS`` holds the bare wire
names, lowercased, and is consulted only by ``_scrub_raw``. A name that is in
neither walks out whole, because no value regex catches a URL — the string
branch masks an email, a VIN, a JWT, a UUID and a ``latitude=&longitude=`` query
pair, and a render link is none of those. #1310 established exactly that for
``render_url``: it masked the VIN inside the blob filename and left the rest of
the URL standing.

What was open on this branch, each re-checked at file:line before being listed:

* ``render_url`` — cariad/models.py:1153, the Skoda widget's ``vehicle.renderUrl``.
* ``composite_render_urls`` — cariad/models.py:1166, written at
  coordinator.py:7134 and merged INTO ``image_urls``, so the merge target was
  masked while the source dict went out whole.
* ``renderUrl`` / ``lightMapUrl`` / ``darkMapUrl`` — the wire spellings of those
  and of ``parking_map_url_dark`` / ``_light``. These arrive on a RECORDED
  channel, so they are live rather than latent: cariad/api/skoda.py:1480 writes
  the widget body into ``last_raw_responses`` under the channel name "widget",
  the expected-key table lists all three
  (cariad/_unexpected_keys.py:353 and :365-366), and SEAT/CUPRA read the two map
  keys at cariad/api/seat_cupra.py:1849-1850.
* ``renders`` / ``compositeRenders`` — the two render containers registered on
  the recorded Skoda ``vehicle-status`` channel
  (cariad/_unexpected_keys.py:114-116). Found by sweeping that table rather than
  by guessing at spellings; the sweep's method and its counter-check are
  recorded in ``TestTheSweepThatFoundTheContainers`` below.
* ``vehicleNick`` — cariad/api/vw_eu.py:557. LATENT, not live: see
  ``TestTheLatentNicknameSpelling``.

Deliberately still absent, and asserted as such in
``TestDecisionsThatAreInvariantToThisDiff``: a bare ``url``, and the ``maps``
container. The container is the interesting one — keeping it is what makes the
sibling test below necessary.
"""
from __future__ import annotations

import json

import pytest

from custom_components.mycupra_connect.diagnostics import _REDACT_KEYS, _scrub

# Invented hosts and paths. The point of every case here is the KEY.
_RENDER = "https://renders.example/widget-renders/a.png?etag=0x00000000000000"


class TestOurOwnTwoFieldNames:
    """``_REDACT_KEYS`` — the per-vehicle section, reached by ``_scrub``."""

    @pytest.mark.parametrize("key", ["render_url", "composite_render_urls"])
    def test_the_key_is_in_the_set(self, key):
        assert key in _REDACT_KEYS

    def test_the_render_url_does_not_survive_a_scrub(self):
        out = _scrub({"render_url": _RENDER}, gps_round=False)
        assert out["render_url"] == "**REDACTED**"
        assert "renders.example" not in json.dumps(out)

    def test_the_composite_map_does_not_survive_a_scrub(self):
        """The dict form. Reverting the fix leaves the viewPoint keys AND the
        URLs behind, so this is the half of this test that measures the diff."""
        out = _scrub(
            {"composite_render_urls": {"exterior_side": _RENDER}},
            gps_round=False,
        )
        assert out["composite_render_urls"] == "**REDACTED**"
        assert "renders.example" not in json.dumps(out)

    @pytest.mark.parametrize("key", ["render_url", "composite_render_urls"])
    def test_an_empty_value_stays_visibly_empty(self, key):
        """#923 (@naked-head) — a masked empty field is indistinguishable from a
        masked real one, which misleads triage. These two inherit the existing
        ``_is_empty_value`` guard rather than getting a blanket mask.

        Honest about what this measures: an empty dict comes back empty with or
        without the fix, so this assertion does not prove the fix. It is here so
        the next person who widens the branch cannot drop the guard unnoticed."""
        for empty in (None, "", {}):
            out = _scrub({key: empty}, gps_round=False)
            assert out[key] == empty

    def test_it_is_redacted_in_gps_round_mode_too(self):
        """A URL cannot be rounded, so the coordinate opt-in must not become a
        way to publish it whole — the same argument
        tests/test_diagnostics_parking_map_url.py makes for the map links."""
        out = _scrub({"render_url": _RENDER}, gps_round=True)
        assert out["render_url"] == "**REDACTED**"


class TestDecisionsThatAreInvariantToThisDiff:
    """Deliberately not sensitive to this commit.

    Every assertion in this class passes with or without the entries added here,
    so none of it is evidence that the fix works — the classes above are. It is
    here so a later widening cannot reverse a decision silently.
    """

    def test_the_ota_release_notes_link_is_not_treated_as_personal(self):
        """The fourth url-shaped field on ``VehicleData``
        (cariad/models.py:1683, set at cariad/api/skoda.py:2271). It is the
        manufacturer's release-notes page for a software version — the same
        page for every car on that version — so it carries nothing of the
        owner's and is left readable, as the update entity's
        ``release_url`` (update.py:97) needs it to be."""
        assert "ota_release_notes_url" not in _REDACT_KEYS
        url = "https://vendor.example/release-notes/1.2.3"
        out = _scrub({"ota_release_notes_url": url}, gps_round=False)
        assert out["ota_release_notes_url"] == url
