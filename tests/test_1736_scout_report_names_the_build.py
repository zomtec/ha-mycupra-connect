# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Scout or error report has to say which build produced it.

The report builder has rendered an ``Integration:`` line since v1.9.0 — when it
is handed a version. The coordinator never handed it one, so every report that
reached us was build-less, and three issues in one week (#1730, #1736, #1738)
opened with "which version are you on". In #1730 the answer was that the field
had been mapped thirty-seven minutes before the report was filed.

The renderer was never the problem, so what is tested here is the wiring — and
one thing that is not wiring at all. The first attempt resolved the version in
``async_setup`` by awaiting ``async_get_integration``, and that hung the suite:
handed a mocked hass, the real loader goes looking for the integration on disk
and does not come back. ``test_an_unloaded_integration_costs_nothing`` is that
case. Against the awaiting version it does not fail, it hangs — which is worse,
and worth knowing about.
"""
from __future__ import annotations



def test_the_resolver_stays_synchronous():
    """Source-level, and deliberately so: the awaiting variant HANGS here.

    A behavioural test cannot distinguish "returned empty" from "never
    returned" without a timeout the suite does not have, so the thing that
    must not come back is named instead.
    """
    import inspect

    from custom_components.mycupra_connect import _version as vmod
    from custom_components.mycupra_connect import coordinator as mod

    # The lookup itself moved into _version when the Porsche login report
    # (#1737) needed the same line — so the guard follows it there, and still
    # pins the coordinator's side as a plain synchronous delegation.
    helper = inspect.getsource(vmod.integration_version)
    assert "async_get_loaded_integration" in helper
    assert "await " not in helper
    assert not inspect.iscoroutinefunction(vmod.integration_version)

    src = inspect.getsource(mod.VagConnectCoordinator._integration_version)
    assert "integration_version" in src
    assert "await " not in src
    assert not inspect.iscoroutinefunction(
        mod.VagConnectCoordinator._integration_version)
