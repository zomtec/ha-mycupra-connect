# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reporter Pipeline — shared 1-click bug-discovery workflow.

Formats what ``_error_reporter.py`` collected (Markdown, the pre-filled GitHub
URL, opt-in payload sizes). The functions are pure; only the
``ensure_*_issue`` helpers touch the issue registry.

UX contract (from v1.9.0 README announcement, all 8 languages):

1. HA Repair Notification appears under Settings → System → Repairs
   ("Bell" icon turns red).
2. User clicks "Learn more" → modal with summary + 2 buttons:
      "Report on GitHub" — opens browser at a pre-filled issue URL
      "Copy for Forum/Facebook" — copies a Markdown blurb to clipboard
        (handled in HA frontend via ``learn_more_url`` deep link;
        Markdown is also embedded in the description so users can
        copy-paste manually)
3. NEVER auto-pushes. GDPR / HACS rules / GitHub ToS forbid it.

Privacy guarantee: every value that lands in the report goes through
``mask_vin`` / ``_redact`` / ``mask_value`` in the upstream modules.
This module does NOT mask — it formats already-masked data. If you
ever change that, audit the call sites first.
"""

from __future__ import annotations

import urllib.parse
from datetime import datetime, timezone
from typing import Iterable

import homeassistant.helpers.issue_registry as ir
from homeassistant.core import HomeAssistant

from ..const import DOMAIN
from ._error_reporter import ErrorRecord
from ._unexpected_keys import _VIN_RE

# GitHub caps issue-URL query params at ~8KB total. v2.11.4 dropped
# this from 6500 to 4000 because urllib.parse.quote inflates markdown
# bodies ~1.5x (most chars stay literal, but newlines, brackets and
# backticks all expand). Some Chrome / Firefox builds silently drop the
# body param when the FINAL encoded URL crosses 8KB, producing the
# empty-body issues we saw in #409 and #412. 4000 raw → ~6000 encoded
# leaves comfortable headroom.
_GITHUB_BODY_MAX = 4000
# Hard ceiling on the FINAL encoded issue URL. GitHub's backend 414s past ~8 KB,
# but in practice a pre-filled link stopped being submittable well below that
# (a 20-error acpp 401 report at ~7.7 KB couldn't be sent — browser/UI limits
# bite lower than the server's). Cap conservatively: the full report is always
# in Diagnostics, so trimming the pre-filled URL harder costs nothing.
_GITHUB_URL_MAX = 6500

# Repo where users land for crowd-sourced bug reports. Keeping this
# constant means we can swap to a discussions URL later without touching
# the call sites.
_REPO_URL = "https://github.com/zomtec/ha-mycupra-connect"

ISSUE_ID_ERROR_REPORTER = "error_reporter_findings"


# ---------------------------------------------------------------------------
# Privacy guard — the model-name choke point
# ---------------------------------------------------------------------------


def _safe_model(model: str | None, *, vin: str | None = None) -> str | None:
    """Return a privacy-safe model name, or ``None`` to omit it entirely.

    The model is meant to be a *generic* label like ``"ID.4"`` — fine to put
    in a public GitHub issue title/body. But for some brands (notably Audi,
    whose CARIAD/myAudi vehicle list ships the VIN as the vehicle "name" when
    the owner never renamed the car) the value we receive is the raw 17-char
    VIN — a privacy-sensitive identifier that ties to registration and
    ownership records. The footer claims "VINs masked to last 6 chars", so a
    full VIN leaking through the title/model bypasses that guarantee.

    This is the single choke point every report flows through, and against a
    VIN the guard here is bulletproof regardless of how the upstream resolved
    the model. It is NOT a general guarantee that the value is generic, which
    the enumeration below makes plain: anything that is not VIN-shaped passes
    through unchanged, a freely chosen vehicle name included.

    That gap is live. api/vw_eu.py keeps the owner-set nickname out of the
    model slot for VW and Audi, but api/skoda_official.py assigns
    ``d.model = v.get("name")``, and that endpoint documents the field as the
    user-defined vehicle name. So a name an owner typed can still reach a
    public issue title by that path, and it will not be stopped here. Widening
    this function is the obvious move and the wrong one until somebody decides
    what to do about the ambiguity at source: the same field carries the model
    for every owner who never renamed the car, so filtering it blind costs them
    their model line.

    - empty / whitespace-only  → ``None`` (caller omits the line)
    - contains a VIN substring (17-char VIN charset, any case) → ``None``
    - equals this vehicle's VIN (case-insensitive) → ``None``
    - anything else → the trimmed model, passed through unchanged

    We *omit* rather than mask-to-6: a 6-char VIN tail is not a "model" and
    would only confuse triage. The brand alone is enough to scope the issue,
    and the per-record masked VIN (``r.vin_masked``) still gives a maintainer
    a disambiguator inside the body.
    """
    if not model:
        return None
    trimmed = model.strip()
    if not trimmed:
        return None
    if vin and trimmed.upper() == vin.strip().upper():
        return None
    # Catch an embedded VIN in ANY case — a suffixed "<VIN> Quattro" or a
    # lowercased VIN — via search()+upper(), not an all-or-nothing uppercase
    # fullmatch (a model containing a full 17-char VIN is never legitimate).
    if _VIN_RE.search(trimmed.upper()):
        return None
    return trimmed


# ---------------------------------------------------------------------------
# Markdown formatters — pure functions, easy to unit-test
# ---------------------------------------------------------------------------


def build_error_report(
    records: Iterable[ErrorRecord],
    *,
    brand: str,
    model: str | None = None,
    integration_version: str = "",
) -> str:
    """Format Error Reporter records as a copy-pasteable Markdown body.

    One section per error — exception type as a heading, then a fenced
    code block with the message + truncated traceback. The maintainer
    needs the traceback to find the call site; the user has already had
    it scrubbed of tokens by ``_redact`` upstream.
    """
    records_list = list(records)
    if not records_list:
        return ""

    model = _safe_model(model)

    lines: list[str] = []
    lines.append(f"## Error Reporter — {len(records_list)} recent error(s)")
    lines.append("")
    lines.append(f"- **Brand:** `{brand}`")
    if model:
        lines.append(f"- **Model:** `{model}`")
    if integration_version:
        lines.append(f"- **Integration:** `mycupra_connect {integration_version}`")
    lines.append(
        f"- **Reported at:** `{datetime.now(tz=timezone.utc).isoformat(timespec='seconds')}`"
    )
    lines.append("")

    for idx, r in enumerate(records_list, start=1):
        lines.append(f"### {idx}. `{r.exception_type}` at {r.timestamp}")
        # #1808 — a persistent failure is now one record with a count,
        # so say how persistent it is instead of hiding it in the buffer.
        if getattr(r, "repeat_count", 1) > 1:
            lines.append(
                f"- **Seen:** {r.repeat_count} times in a row "
                "(the timestamp above is the first occurrence)"
            )
        if r.endpoint:
            lines.append(f"- **Endpoint:** `{r.endpoint}`")
        rec_model = _safe_model(r.model)
        if rec_model:
            lines.append(f"- **Model:** `{rec_model}`")
        if r.model_year is not None:
            lines.append(f"- **Model year:** `{r.model_year}`")
        if r.firmware:
            lines.append(f"- **Firmware:** `{r.firmware}`")
        if r.vin_masked:
            lines.append(f"- **VIN:** `{r.vin_masked}`")
        lines.append("")
        lines.append("```")
        lines.append(r.message_masked or "(no message)")
        if r.traceback_masked:
            lines.append("")
            lines.append(r.traceback_masked.rstrip())
        lines.append("```")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "_Privacy: VINs masked, Bearer/JWT/UUID/email tokens stripped from "
        "messages and tracebacks. No credentials are included. "
        "A file you attach yourself is not covered by this: a portal export is named with your full VIN, so rename it first if you would rather not publish it._"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# GitHub URL builder — pure function
# ---------------------------------------------------------------------------


def github_issue_url(
    title: str,
    body: str,
    *,
    repo_url: str = _REPO_URL,
    labels: tuple[str, ...] = (),
    body_max: int = _GITHUB_BODY_MAX,
) -> str:
    """Build a pre-filled GitHub issue URL.

    Truncates the body if it would push past the URL limit (browsers
    silently drop everything past ~8KB, and GitHub's own backend rejects
    longer query strings with a 414). When truncation kicks in we append
    a marker so reviewers know there's more locally.

    The URL is safe to feed straight into ``learn_more_url`` on a HA
    repair issue, or to print and copy to clipboard.

    The cap is on the FINAL ENCODED url, not the raw body: url-encoding a
    traceback-heavy body inflates it far more than the ~1.5x a prose body
    costs (paths, ``^^^^`` carets, newlines, brackets and spaces all become
    ``%XX``), so a raw-length cap alone could still produce an un-submittable
    URL — a 20-error acpp 401 report did exactly that. We truncate on the raw
    length first (cheap), then shrink until the encoded URL is safely under
    GitHub's ~8 KB ceiling.
    """
    marker = (
        "\n\n_… truncated — full report available via "
        "Settings → Devices → MyCupra Connect → Diagnostics._"
    )

    def _build(text: str) -> str:
        params: list[tuple[str, str]] = [("title", title), ("body", text)]
        if labels:
            params.append(("labels", ",".join(labels)))
        qs = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        return f"{repo_url.rstrip('/')}/issues/new?{qs}"

    truncated = len(body) > body_max
    if truncated:
        body = body[: body_max - len(marker)]
    url = _build(body + (marker if truncated else ""))
    # Encoded-length backstop: shrink the body geometrically until the whole
    # URL fits under _GITHUB_URL_MAX. Converges in a few passes; the floor guard
    # stops it if even a minimal body + a long title would overflow.
    while len(url) > _GITHUB_URL_MAX and len(body) > 200:
        body = body[: int(len(body) * 0.85)]
        truncated = True
        url = _build(body + marker)
    return url


# ---------------------------------------------------------------------------
# HA Repair-issue glue — only function in this module that touches HA
# ---------------------------------------------------------------------------


def ensure_error_reporter_issue(
    hass: HomeAssistant,
    *,
    entry_id: str,
    records: Iterable[ErrorRecord],
    brand: str,
    model: str | None = None,
    integration_version: str = "",
) -> None:
    """Create or refresh the Error Reporter repair issue for one entry.

    Mirrors ``ensure_unexpected_keys_issue`` but for runtime exceptions.
    Severity is ERROR (vs WARNING for unexpected keys) — runtime errors
    likely mean a feature is broken, not just unmapped.

    ``records`` is the *current* ring buffer contents — caller passes
    ``buffer.records`` directly. Empty buffer → issue is deleted.
    """
    records_list = list(records)
    issue_id = f"{entry_id}_{ISSUE_ID_ERROR_REPORTER}"

    if not records_list:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return

    body = build_error_report(
        records_list,
        brand=brand,
        model=model,
        integration_version=integration_version,
    )
    safe_model = _safe_model(model)
    brand_model = f"{brand} {safe_model}" if safe_model else brand
    url = github_issue_url(
        f"[Error Reporter] {len(records_list)} recent error(s) on {brand_model}",
        body,
        labels=("error-reporter", brand),
    )

    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="error_reporter_findings",
        translation_placeholders={
            "brand": brand,
            "count": str(len(records_list)),
        },
        learn_more_url=url,
    )
