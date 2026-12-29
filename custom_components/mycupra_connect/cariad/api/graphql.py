# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Names and selection of the vehicle render images."""

from __future__ import annotations

RENDER_IMAGE_TYPES: list[dict[str, str]] = [
    {
        "media_type":       "MYAPN8NB",
        "entity_suffix":    "render_side_lg",
        "tag":              "side_large",
        "view_description": "Seitenprofil groß",
        "recommended_use":  "⭐ Empfohlen für Lovelace-Karten und Dashboards",
        "file_size_approx": "309 KB",
    },
    {
        "media_type":       "MYAAN8NB",
        "entity_suffix":    "render_angle_lg",
        "tag":              "angle_large",
        "view_description": "3/4-Ansicht groß",
        "recommended_use":  "Dashboard-Karten, Picture-Entity Cards",
        "file_size_approx": "879 KB",
    },
    {
        "media_type":       "MS_MYP5",
        "entity_suffix":    "render_medium",
        "tag":              "medium",
        "view_description": "3/4-Ansicht mittel",
        "recommended_use":  "Standard-Karten, Grid-Layouts",
        "file_size_approx": "196 KB",
    },
    {
        "media_type":       "MYAPN3NB",
        "entity_suffix":    "render_side_sm",
        "tag":              "side_small",
        "view_description": "Seitenprofil klein",
        "recommended_use":  "Kompakte Seitenansicht, horizontale Karten",
        "file_size_approx": "158 KB",
    },
    {
        "media_type":       "MS_MYP4",
        "entity_suffix":    "render_small",
        "tag":              "small",
        "view_description": "3/4-Ansicht klein",
        "recommended_use":  "Kleine Karten, Sidebar-Widgets",
        "file_size_approx": "117 KB",
    },
    {
        "media_type":       "MS_MYP3",
        "entity_suffix":    "render_icon",
        "tag":              "icon",
        "view_description": "3/4-Ansicht Icon",
        "recommended_use":  "Mini-Icon in Listen, Badges, Chip-Cards",
        "file_size_approx": "76 KB",
    },
    {
        "media_type":       "MYAAN3NB",
        "entity_suffix":    "render_angle_hd",
        "tag":              "angle_hd",
        "view_description": "3/4-Ansicht HD",
        "recommended_use":  "Hero-Banner, Vollbild-Dashboards, Wallpaper",
        "file_size_approx": "1.7 MB",
    },
]

# Quick lookup: media_type → metadata dict
RENDER_TYPE_BY_MEDIA: dict[str, dict[str, str]] = {
    r["media_type"]: r for r in RENDER_IMAGE_TYPES
}

# Preferred order for "best single image" fallback
_PREFERRED_ORDER = [r["media_type"] for r in RENDER_IMAGE_TYPES]


class VehicleImageFetcher:
    """Pick the render image to show."""

    @staticmethod
    def primary_url(image_urls: dict[str, str] | None) -> str | None:
        """Best single render for entity_picture, across BOTH render backends.

        v4.7.11 (parity ADOPT, #1229 hero selection) — image_urls arrives keyed
        two different ways: the vgql (Audi/VW connected) backend keys it by
        media-type id (``MYAPN8NB`` …), while the vw.de exterior-render backend
        keys it by ``view_direction_angle`` strings (``side_left`` …). A hero
        shot reads best as a side/profile ¾ view, so prefer those with a tolerant
        case-insensitive substring chain over the KEYS: tier 1 side/profile,
        tier 2 ¾-angle/front, tier 3 the curated vgql media-id order (so a
        connected Audi still gets its best media id — its codes contain none of
        the tier 1/2 needles and fall straight through), tier 4 any first value.
        Mirrors the hero-render selection approach of the Škoda and Audi
        community integrations' image handling; reimplemented here, no code copied.
        """
        if not image_urls:
            return None
        # #2256 — an interior view is never the hero while another view is
        # there. Škoda keys its composite renders by view point in the order
        # the API lists them (``interior_side`` can come before
        # ``exterior_side``), so "first key with 'side'" put the rear seats
        # on the map. Interior keys are tried last, by the same tiers.
        outside = {k: v for k, v in image_urls.items() if "interior" not in k.lower()}
        # tier 1 (side/profile) then tier 2 (¾-angle/front) — substring over the
        # view-direction keys; first key matching the tier wins.
        for needles in (("side", "profile", "seiten"), ("3_4", "angle", "front")):
            for key, val in outside.items():
                if val and any(n in key.lower() for n in needles):
                    return val
        # tier 3 — curated vgql media-id order (Audi/VW connected backend).
        for mt in _PREFERRED_ORDER:
            url = outside.get(mt)
            if url:
                return url
        # tier 4 — any other outside view, then the interior views by tier.
        rest = next((v for v in outside.values() if v), None)
        if rest:
            return rest
        for needles in (("side", "profile", "seiten"), ("3_4", "angle", "front")):
            for key, val in image_urls.items():
                if val and any(n in key.lower() for n in needles):
                    return val
        # tier 4 — anything present.
        return next(iter(image_urls.values()), None)

    @staticmethod
    def best_url(image_urls: dict[str, str] | None) -> str | None:
        """Return the best available image URL.

        v4.7.11 — delegates to ``primary_url`` so every entity_picture consumer
        (entity_base) inherits the hero side/¾ preference with zero new entities.
        """
        return VehicleImageFetcher.primary_url(image_urls)
