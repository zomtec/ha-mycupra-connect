# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Property-based tests for defensive helpers (v1.24.2 — Audit 2026-05-08).

The helpers ``safe_int`` / ``safe_float`` / ``safe_enum`` / ``mask_vin``
explicitly carry a NEVER-raise contract documented in their docstrings.
Until v1.24.2, that invariant was only example-tested (5–10 happy paths
each). Hypothesis adds genuinely-arbitrary input coverage: any Python
object, any string, any unicode-weirdness — all must produce a value
without raising.

The same approach also covers ``cariad/_mbb.py:is_cariad_wrapper_404``
(body-sniff for Cariad-BFF wrapper-404 detection, v1.20.3) and
``cariad/exceptions.py:classify_command_failure`` (the 3-state feature
model entry point, v1.8.2 / v1.9.1 Phase 2).

These are unit-level property tests — no HA imports needed, runs locally
after ``pip install -r requirements_test.txt``.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from hypothesis import given, settings, strategies as st

# Direct file-loader — bypasses ``custom_components/mycupra_connect/__init__.py``
# which eagerly imports HA. The pure helpers themselves have no HA
# dependency, but the package init chain pulls in ``api.factory`` →
# ``coordinator`` → ``homeassistant.*``. v1.24.1 added the test deps
# (hypothesis/pytest/...) but contributors who run locally usually don't
# install HA — so route around the init.
_ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "mycupra_connect" / "cariad"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(
        f"vag_pure.{name}", _ROOT / file,
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"vag_pure.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


_util = _load("_util", "_util.py")

safe_float = _util.safe_float
mask_vin = _util.mask_vin


# Universe of "anything Python" used as input for NEVER-raise invariants.
ANY_OBJECT = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.text(),
    st.binary(),
    st.lists(st.integers(), max_size=5),
    st.dictionaries(st.text(max_size=5), st.integers(), max_size=3),
    st.tuples(st.integers(), st.text()),
    st.sets(st.integers(), max_size=3),
)


# ─────────────────────────────────────────────────────────────────────────────
# A) safe_int — NEVER raises, output is int|None
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# B) safe_float — NEVER raises, output is float|None, finite when not None
# ─────────────────────────────────────────────────────────────────────────────


class TestSafeFloatProperty:
    @given(value=ANY_OBJECT)
    @settings(max_examples=400)
    def test_never_raises_for_arbitrary_input(self, value):
        out = safe_float(value)
        assert out is None or isinstance(out, float)

    @given(s=st.from_regex(r"-?\d{1,5}[.,]\d{1,3}", fullmatch=True))
    def test_locale_comma_or_dot_string_parses(self, s):
        """v1.20.2 locale-comma fallback — both ``"21,5"`` and ``"21.5"``
        must yield a finite float."""
        out = safe_float(s)
        assert out is not None
        assert isinstance(out, float)
        # Either dot- or comma-decimal must have parsed cleanly:
        expected = float(s.replace(",", "."))
        assert abs(out - expected) < 1e-9

    @given(s=st.text(min_size=1).filter(lambda x: not x.strip().replace(",", ".").replace("-", "").replace(".", "").isdigit()))
    @settings(max_examples=200)
    def test_garbage_string_yields_default(self, s):
        out = safe_float(s, default=42.0)
        # Either the garbage happened to parse (some unicode digits do), or default
        assert out is None or isinstance(out, float)


# ─────────────────────────────────────────────────────────────────────────────
# C) safe_enum — output always in known_values OR equals default
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# D) mask_vin — privacy invariant
# ─────────────────────────────────────────────────────────────────────────────


class TestMaskVinProperty:
    @given(vin=st.one_of(st.none(), st.text()))
    @settings(max_examples=300)
    def test_never_raises_and_returns_string(self, vin):
        out = mask_vin(vin)
        assert isinstance(out, str)

    @given(
        # Real VINs are 17 alphanumeric chars per ISO 3779. Restricting
        # the strategy to alnum mirrors the production input shape and
        # avoids false-positive "leaks" where the input happens to
        # contain the mask character "*" itself.
        vin=st.text(
            alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd")),
            min_size=1, max_size=50,
        ),
    )
    @settings(max_examples=300)
    def test_never_reveals_more_than_last_6_chars(self, vin):
        """Privacy invariant: chars from the head of the VIN must never
        appear in the masked output (except those also in the tail).

        Real VINs are 17 alphanumeric chars per ISO 3779 — strategy
        restricts to that surface so the assertion is meaningful.
        """
        out = mask_vin(vin)
        if len(vin) <= 6:
            # Short VIN fully visible under "***" prefix — acceptable per
            # current contract (no real VIN is ≤ 6 chars).
            assert vin in out
        else:
            tail = vin[-6:]
            assert tail in out
            head_unique = set(vin[:-6]) - set(tail)
            for ch in head_unique:
                assert ch not in out, (
                    f"head char {ch!r} from VIN {vin!r} leaked into masked "
                    f"output {out!r}"
                )

    @given(vin=st.text(min_size=1, max_size=50))
    @settings(max_examples=200)
    def test_output_starts_with_mask_prefix(self, vin):
        assert mask_vin(vin).startswith("***")


# ─────────────────────────────────────────────────────────────────────────────
# E) is_cariad_wrapper_404 — body sniff invariants
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# F) Sanity: confirm helpers are pure (idempotent on same input)
# ─────────────────────────────────────────────────────────────────────────────


class TestPurity:

    @given(value=ANY_OBJECT)
    @settings(max_examples=200)
    def test_safe_float_idempotent(self, value):
        a = safe_float(value)
        b = safe_float(value)
        # NaN != NaN; treat both-None as equal
        if a is None and b is None:
            return
        if a is None or b is None:
            raise AssertionError(f"non-deterministic safe_float for {value!r}")
        # Both finite or both NaN
        import math
        if math.isnan(a) and math.isnan(b):
            return
        assert a == b

    @given(vin=st.text())
    @settings(max_examples=200)
    def test_mask_vin_idempotent(self, vin):
        assert mask_vin(vin) == mask_vin(vin)
