# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A release body that was 44 681 characters long.

Measured, not estimated: v5.1.0's published release body is **44 681
characters over 654 lines**, because ``release.yml`` pasted the version's whole
``CHANGELOG.md`` section into it verbatim. That body is what Home Assistant
shows in its update dialog and what HACS shows in the store listing, so on a
phone the part a reader needs first — what changed, and does it affect me —
sat under paragraphs of measurement and reasoning.

The reasoning is the point of the changelog and none of it is removed. It just
does not belong in a notification. So there are two documents for two
audiences:

* **the release body** — one line per change, each with its issue number and
  the people who reported or fixed it;
* **CHANGELOG.md** — unchanged, still the long form, linked from the body at
  the version's own tag so a reader (or a model summarising the release) is one
  click from the full account rather than from a shortened truth.

Nothing is maintained twice. Every entry already opens with a bold title, and
that title *is* the short form — these tests pin that the short body is derived
from it rather than written alongside it, because a second hand-kept list would
drift and no test would notice.
"""
from __future__ import annotations

import pathlib
import re
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_release_notes as brn  # noqa: E402


# ── fixtures ───────────────────────────────────────────────────────────────


def _changelog() -> str:
    return (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


_HEADINGS = re.compile(r"^## \[([^\]]+)\]", re.MULTILINE)


def _newest_section_with_entries() -> tuple[str, str]:
    """``(heading, section_text)`` for the newest section that has entries.

    Deliberately not hardcoded to ``[Unreleased]``. Right after a release that
    section is empty, and every assertion below that iterates over its entries
    would then pass by iterating over nothing — the vacuous-pass shape this
    file exists to prevent elsewhere. Walking to the newest non-empty section
    means these tests keep testing something on every day of the cycle.
    """
    changelog = _changelog()
    for heading in _HEADINGS.findall(changelog):
        section = brn.section_for(changelog, heading)
        if brn.split_entries(section):
            return heading, section
    pytest.fail("no CHANGELOG section has any '- **…**' entries")


#: An entry opener, counted straight out of the source for comparison against
#: the generated body. Counted independently of split_entries on purpose: if
#: the splitter silently dropped entries, a count taken from the splitter
#: itself would agree with it and prove nothing.
_ENTRY_OPENER = re.compile(r"^- \*\*", re.MULTILINE)


# ── the shape the user reads ────────────────────────────────────────────────


def test_every_entry_becomes_exactly_one_line() -> None:
    """No change is dropped, and none is split in two.

    This is the assertion that makes "shorter" safe. A body that is short
    because it lost half the entries would satisfy every size bound here.
    """
    heading, section = _newest_section_with_entries()
    expected = len(_ENTRY_OPENER.findall(section))
    assert expected >= 1

    body = brn.build(_changelog(), "9.9.9", heading)
    produced = [ln for ln in body.splitlines() if ln.startswith("- ")]
    assert len(produced) == expected, (
        f"{expected} entries in [{heading}] produced {len(produced)} lines"
    )


def test_no_line_is_empty() -> None:
    """The first version emitted a bare ``- `` per group.

    The prose that sits between a group heading and its first bullet was being
    buffered as an entry, so each group opened with an empty bullet and the
    change count was inflated — 17 reported for 15 real changes.
    """
    heading, _ = _newest_section_with_entries()
    body = brn.build(_changelog(), "9.9.9", heading)
    for line in body.splitlines():
        if line.startswith("- "):
            assert line.strip() not in ("-", "- "), "an empty bullet is back"
            assert len(line) > 12, f"suspiciously short line: {line!r}"


def test_each_line_names_its_issue() -> None:
    """What was asked for: the ticket number, on the line.

    Enforced against the real changelog rather than a fixture, so an entry
    written without a reference fails here instead of reaching a release body
    where a reader cannot look the change up.
    """
    heading, _ = _newest_section_with_entries()
    body = brn.build(_changelog(), "9.9.9", heading)
    unnumbered = [
        ln for ln in body.splitlines()
        if ln.startswith("- ") and not re.search(r"#\d{2,6}", ln)
    ]
    assert not unnumbered, (
        "these changes carry no issue or PR number, so a reader cannot look "
        f"them up: {unnumbered}"
    )


#: An entry that credits nobody on purpose says why, in a comment that the
#: rendered changelog and the release body do not show. Without a reason the
#: comment does not count: "no-credit" alone is how a forgotten thanks looks.
_NO_CREDIT = re.compile(r"<!--\s*no-credit:\s*(\S[^>]*?)\s*-->")


def _credit_problems(section: str) -> list[str]:
    """Titles of entries that neither thank an @handle nor say why not."""
    missing = []
    for _group, entries in brn.split_entries(section):
        for entry in entries:
            if brn.handles_of(entry) or _NO_CREDIT.search(entry):
                continue
            missing.append(brn.title_of(entry))
    return missing


def test_each_entry_thanks_someone_or_says_why_not() -> None:
    """The release body credits people only through an @handle in the entry.

    Until 2 December 2026 nothing checked that, and 146 entries from 5.1.1 to
    5.9.0 named nobody: 5.9.0 thanked no one on any of its 24 lines, although
    each change came from someone's report. They were added afterwards (#2287).
    This makes the omission fail here instead of in a published release. An
    entry that has nobody to credit, for example a change the maintainer found
    in the code, says so with ``<!-- no-credit: reason -->``.
    """
    heading, section = _newest_section_with_entries()
    missing = _credit_problems(section)
    assert not missing, (
        f"these [{heading}] entries thank nobody; end each with "
        "'Thanks to @handle.' for the person who reported it or delivered the "
        "data, or add '<!-- no-credit: reason -->': " + "; ".join(missing)
    )


def test_the_credit_rule_has_teeth() -> None:
    """Positive control for the rule above, on a fixture section."""
    section = (
        "### Behoben / Fixed\n\n"
        "- **A fix with a reporter (#1001).** Body. Thanks to @someone.\n"
        "- **A fix nobody reported (#1002).** Body. <!-- no-credit: found in review -->\n"
        "- **A fix that forgot the thanks (#1003).** Body.\n"
        "- **A marker without a reason (#1004).** Body. <!-- no-credit: -->\n"
        "- **Only the maintainer named (#1005).** Body by @its-me-prash.\n"
    )
    assert _credit_problems(section) == [
        "A fix that forgot the thanks",
        "A marker without a reason",
        "Only the maintainer named",
    ]


def test_a_no_credit_comment_stays_out_of_the_release_body() -> None:
    entry = "- **A fix nobody reported (#1002).** Body. <!-- no-credit: found in review -->"
    line = brn.short_line(entry)
    assert "no-credit" not in line and "<!--" not in line, line
    assert "thanks" not in line, line


def test_a_number_in_the_title_moves_out_of_it() -> None:
    """Some entries write their own number into the bold title.

    This was first fixed the other way round — the title kept ``(#1902)`` and
    the duplicate was stripped from the reference list — and that was wrong in
    a way only a line-by-line audit of the real output caught: the entry also
    cites ``#1661`` as precedent, so suppressing its own number left
    ``… battery again (#1902) — #1661``, whose only trailing number belongs to
    a different change. The number is moved out of the title instead, so the
    references list is complete and starts with the right one.
    """
    entry = (
        "- **Something is fixed again (#1902).** The body cites #1661 as the "
        "precedent it follows."
    )
    line = brn.short_line(entry)
    assert line.count("#1902") == 1, f"the number is duplicated: {line}"
    assert "again (#1902)" not in line, "the number is still inside the title"
    assert "#1902 #1661" in line, (
        f"the entry's own number must come first, not the precedent: {line}"
    )


def test_two_numbers_in_the_title_also_move_out_of_it() -> None:
    """An entry about two issues writes both into its title.

    The stripper matched a single ``(#NNN)`` only, so ``(#709, #1950)`` stayed
    where it was and the generated line read ``… were locked (#709, #1950) —
    #709 #1950 #958 #969``. Found by reading the real 5.2.3 body rather than by
    a failing test: the six other entries in that release each cite one issue,
    so nothing exercised the comma form.
    """
    entry = (
        "- **A charging field decided the doors (#709, #1950).** The body also "
        "cites #958 as an earlier report of the same thing."
    )
    line = brn.short_line(entry)
    assert "(#709, #1950)" not in line, f"the numbers are still in the title: {line}"
    assert line.count("#709") == 1, f"#709 is duplicated: {line}"
    assert line.count("#1950") == 1, f"#1950 is duplicated: {line}"
    assert "#709" in line and "#1950" in line, (
        f"moving them out must not drop them: {line}"
    )


def test_the_subject_reference_comes_first() -> None:
    """Source order puts a cited precedent in front of the actual subject.

    The real case: ``The e-mail code step no longer tells you your password is
    wrong`` cites two older hardenings before closing with its own issue, so
    the line read ``#1313 #1679 #1843`` — the number a reader reads first was
    a different, closed change from months earlier.
    """
    entry = (
        "- **The e-mail code step no longer tells you your password is "
        "wrong.** It was hardened for exactly this in "
        "[#1313](https://github.com/x/y/issues/1313) and "
        "[#1679](https://github.com/x/y/issues/1679). "
        "([#1843](https://github.com/x/y/issues/1843))"
    )
    line = brn.short_line(entry)
    assert "#1843 #1313 #1679" in line, line


def test_source_order_is_kept_when_the_entry_gives_no_signal() -> None:
    """The limit of the rule above, and why it is safe.

    Only 3 of 16 entries in this release close with a parenthetical, so the
    trailing form is a habit and not a convention. Entries with neither signal
    already list their subject first — the Scout entry below is about all
    three of its issues — so nothing is reordered for them. Reordering on a
    guess would misfire on the majority.
    """
    entry = (
        "- **An unmappable field stops asking three different people.** It "
        "raised the repair on Volkswagen ([#1831](https://github.com/x/y/issues/1831)), "
        "on an ID.7 ([#1838](https://github.com/x/y/issues/1838)) and on a "
        "Tavascan ([#1861](https://github.com/x/y/issues/1861))."
    )
    assert brn.subject_ref(entry) is None, "an entry with no signal claimed one"
    assert "#1831 #1838 #1861" in brn.short_line(entry)


def test_a_discussion_is_linked_not_hash_numbered() -> None:
    """A bare ``#1415`` would send the reader to the wrong object.

    GitHub numbers Discussions separately from issues and pull requests, so
    ``#1415`` in a release body autolinks to *issue* 1415 — which exists, and
    is somebody else's. The one line in this release whose subject is a
    discussion pointed at an unrelated issue, which is a wrong destination
    rather than an untidy one.
    """
    entry = (
        "- **The Vehicle Status sensor was blank.** @someone reported it on a "
        "Tavascan ([discussion #1415](https://github.com/x/y/discussions/1415)), "
        "and #923 already guaranteed the opposite."
    )
    line = brn.short_line(entry)
    assert "[discussion #1415](https://github.com/x/y/discussions/1415)" in line, line
    assert " #1415" not in line.replace("[discussion #1415]", ""), (
        f"the discussion is still emitted as a bare issue reference: {line}"
    )
    assert "#923" in line, "the ordinary issue reference was lost"


def test_every_discussion_reference_in_the_real_section_is_linked() -> None:
    """Pinned against the shipping changelog, not only a fixture: an entry
    added later with a discussion link must not regress to a bare number."""
    heading, section = _newest_section_with_entries()
    body = brn.build(_changelog(), "9.9.9", heading)
    for num in re.findall(r"/discussions/(\d+)", section):
        assert f"discussion #{num}" in body or f"#{num}" not in body, (
            f"discussion {num} appears as a bare #{num}, which links to issue "
            f"{num} instead"
        )


def test_a_wrapped_title_is_read_whole() -> None:
    """Titles wrap across source lines. Reading only the first line would
    truncate most of them mid-sentence, which is how this was first written."""
    entry = (
        "- **The charge-timer sensors and the charging calendar are no\n"
        "  longer off by your UTC offset.** @someone measured it.\n"
    )
    title = brn.title_of(entry)
    assert title.endswith("off by your UTC offset"), title
    assert "\n" not in title


def test_contributors_are_credited_and_the_maintainer_is_not() -> None:
    """Also what was asked for. The maintainer's own handle is excluded —
    thanking yourself in your own release notes reads badly and it is on every
    entry, so it would crowd out the people who actually reported things."""
    entry = (
        "- **A thing.** @somebody reported it, @another confirmed it, and "
        "@its-me-prash fixed it. @somebody also sent diagnostics."
    )
    line = brn.short_line(entry)
    assert "thanks @somebody, @another" in line, line
    assert "its-me-prash" not in line
    assert line.count("@somebody") == 1, "a handle is credited twice"


def test_many_references_are_capped_not_dropped_silently() -> None:
    """A line with eight numbers on it is not scannable, which is the whole
    point of the short form. The overflow is counted rather than discarded, so
    the line never claims to list them all."""
    entry = "- **A thing.** See #11, #22, #33, #44, #55, #66."
    line = brn.short_line(entry)
    shown = re.findall(r"#\d+", line)
    assert len(shown) == brn._MAX_REFS, line
    assert "+2" in line, f"two references vanished without a trace: {line}"


# ── the long form stays reachable ──────────────────────────────────────────


def test_the_long_form_is_linked_at_the_version_tag() -> None:
    """``main`` would drift: a reader opening v5.2.0's notes in six months must
    land on what v5.2.0 actually said, not on the current file."""
    heading, _ = _newest_section_with_entries()
    body = brn.build(_changelog(), "5.2.0", heading)
    assert "/blob/v5.2.0/CHANGELOG.md" in body, (
        "the changelog link is missing or not pinned to the version's tag"
    )
    assert "CHANGELOG.md" in body


def test_the_body_says_how_many_changes_the_long_form_covers() -> None:
    """So a reader can tell the short body is a summary of a known quantity
    rather than a selection someone made."""
    heading, section = _newest_section_with_entries()
    expected = len(_ENTRY_OPENER.findall(section))
    body = brn.build(_changelog(), "9.9.9", heading)
    assert f"all {expected} change" in body, (
        f"the body does not state the real change count ({expected})"
    )


def test_the_short_body_is_actually_short() -> None:
    """The change list must not grow with the *detail* of the entries, only
    with their count.

    The first version of this compared the WHOLE body against the section and
    it was wrong in a way that only a small release exposes. The body carries a
    fixed header, changelog link and footer that do not shrink with the
    section — measured at 570, 602 and 641 characters against sections of
    2 350, 26 814 and 42 259. On a section with many entries that overhead
    disappears into the ratio; on a one-entry section it is most of the body,
    so the gate failed on the release that was *most* summarised. It had
    passed until then only because every section it had ever seen was large.

    What actually encodes "this is a summary" is the change list itself.
    """
    heading, section = _newest_section_with_entries()
    body = brn.build(_changelog(), "9.9.9", heading)
    changes = [ln for ln in body.splitlines() if ln.startswith("- ")]
    change_chars = sum(len(ln) for ln in changes)
    assert change_chars < len(section) / 4, (
        f"the change list is {change_chars} chars against a {len(section)}-char "
        f"section across {len(changes)} entries — the lines have started "
        "carrying the paragraphs instead of summarising them"
    )
    # and the fixed part stays fixed, so the footer cannot quietly balloon
    overhead = len(body) - change_chars
    assert overhead < 1200, (
        f"the body's non-change part is {overhead} chars; it has been ~600 "
        "and is meant to be a header, a link and a footer"
    )


def test_an_empty_or_missing_section_refuses_rather_than_guessing() -> None:
    """The workflow catches this and falls back to the link. What must not
    happen is a release published with a confidently empty change list."""
    with pytest.raises(SystemExit):
        brn.build("## [1.0.0]\n\nnothing here\n", "9.9.9")
    with pytest.raises(SystemExit):
        brn.build("## [1.0.0]\n\n### Fixed\n\nprose, no entries\n", "1.0.0")
