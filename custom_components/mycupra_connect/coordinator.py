# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coordinator for MyCupra Connect — async polling via own CARIAD API client.

Data flow:
  CARIAD client polls VAG API → poll_loop pushes to HA via async_set_updated_data
  → asyncio.run_coroutine_threadsafe → async_set_updated_data → entities update.

Thread safety:
  _vehicles_lock (threading.Lock) guards self.vehicles.
  CARIAD client (async) writes vehicles dict; HA entities read via coordinator data.
"""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import threading
from typing import Any, Final

from aiohttp import ClientConnectorError, ClientPayloadError, ServerDisconnectedError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_BRAND,
    CONF_ENABLE_REVERSE_GEOCODING,
    CONF_BATTERY_NOMINAL_KWH,
    CONF_FUEL_TANK_CAPACITY,
    CONF_READ_ONLY,
    CONF_SCAN_INTERVAL,
    CONF_STALE_THRESHOLD_HOURS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STALE_THRESHOLD_HOURS,
    MAX_STALE_THRESHOLD_HOURS,
    MIN_STALE_THRESHOLD_HOURS,
    DOMAIN,
)
from homeassistant.helpers import device_registry as dr
from .cariad._channel_merge import (
    _BATCH_SOURCES,
    _HELD_PUSH_SOURCES,
    is_held_source,
    never_counts_as_live,
)
from .cariad._error_reporter import ErrorRingBuffer, record_error
from .cariad._reporter_pipeline import (
    ensure_error_reporter_issue,
)
from .cariad._util import mask_vin
from .cariad.models import VehicleData

_LOGGER = logging.getLogger(__name__)


def _age_s(raw: Any) -> float | None:
    """Seconds since ``raw`` (datetime or ISO string), or None. (#1688)

    Split out of :func:`_capture_age_s` so an age can be measured for a stamp
    that is NOT ``last_seen_at`` — the portal's own ``last_snapshot_at``, which
    answers a different question: not "when did the car record this" but "when
    did the portal last hand us anything".
    """
    if isinstance(raw, datetime):
        ts = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    elif isinstance(raw, str) and raw:
        try:
            ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
    else:
        return None
    return (datetime.now(tz=timezone.utc) - ts).total_seconds()


# #1688 — readings whose CHANGE proves the feed is live. Deliberately a small,
# movement-shaped set: a value that only a driven, charged or opened car alters.
# A config echo (a target temperature, a charge limit) can change without the
# car reporting anything new, so none of those belong here.
_LIVENESS_FIELDS: tuple[str, ...] = (
    "odometer_km",
    "mileage_km",
    "battery_soc",
    "fuel_level",
    "electric_range_km",
    "combustion_range_km",
    "charging_state",
    "is_charging",
    "plug_connected",
    "doors_locked",
    "position_lat",
    "position_lon",
)


def _values_moved(
    previous: dict[str, Any] | None, current: dict[str, Any],
) -> str | None:
    """Name a reading that CHANGED between two polls, or None. (#1688)

    Used one-directionally: a change proves the data is live and overrides a
    frozen capture stamp, while no change proves nothing at all (a parked car
    repeats its readings for days, and that case must keep relying on the
    capture age or a genuinely dead feed would stop being reported).

    Returns the field name rather than a bool so the debug line can say WHICH
    reading moved — without printing the values, which include a position.
    """
    if not isinstance(previous, dict):
        return None
    # A reading relayed by a held push source (a dongle through a phone app)
    # says nothing about whether the car's own feed is alive: it changes after
    # every trip while the portal can be frozen for days. Counted here, one
    # such change would clear the stale-data Repair this rule exists to keep
    # honest, and the owner flipping back to the batch would do it again.
    # A gap-fill-only source (Tibber) is skipped for the same reason; a batch
    # value still counts, so the test is ``never_counts_as_live``, not "not batch".
    prev_owners = previous.get("field_sources")
    cur_owners = current.get("field_sources")

    def _held(owners: Any, key: str) -> bool:
        return isinstance(owners, dict) and never_counts_as_live(owners.get(key))

    for key in _LIVENESS_FIELDS:
        if key not in previous or key not in current:
            continue
        if _held(prev_owners, key) or _held(cur_owners, key):
            continue
        before, now = previous.get(key), current.get(key)
        if before is None or now is None:
            continue
        if before != now:
            return key
    return None


#: Side maps that describe WHERE a snapshot value came from and WHEN the car
#: captured it. They are ordinary keys in the snapshot dict, which is why the
#: gap-fill below has to treat them specially.
_PROVENANCE_MAPS = (
    "field_sources", "field_captured_ts", "field_source_leaf", "field_carried_since",
    "field_captured_inherited",
)


def _release_held(data: dict[str, Any], keys: list[str]) -> None:
    """Remove a held push source's side-map entries for *keys*, in place.

    For a field whose held value was just replaced by one of this car's own
    (the value itself is the caller's business). Without this the new value
    would keep the dongle's name and capture time. The held source's token
    leaves ``source_channel`` once it owns no field any more.
    """
    for name in (*_PROVENANCE_MAPS, "ambiguous_fields"):
        entries = data.get(name)
        if isinstance(entries, dict):
            for key in keys:
                entries.pop(key, None)
    owners = data.get("field_sources")
    if isinstance(owners, dict) and any(
        is_held_source(src) for src in owners.values()
    ):
        return
    channel = data.get("source_channel")
    if isinstance(channel, str):
        data["source_channel"] = "+".join(
            t for t in channel.split("+") if t and t not in _HELD_PUSH_SOURCES
        ) or None


_ENUM_OPTIONS: dict[str, frozenset[str]] | None = None


def _enum_options_by_data_key() -> dict[str, frozenset[str]]:
    """Each enum sensor's data key mapped to the states it will accept.

    Read from the sensor descriptors themselves rather than restated here, so an
    enum sensor added later is covered without anyone having to remember a second
    list — the completeness of this map is the whole point of it. ``sensor``
    imports this module, so the import is deferred and the result cached.
    """
    global _ENUM_OPTIONS  # noqa: PLW0603
    if _ENUM_OPTIONS is None:
        from .sensor import SENSOR_DESCRIPTIONS  # noqa: PLC0415

        # Bound to locals before the test, deliberately: a truthiness check on
        # ``getattr(desc, "options", None)`` does not narrow ``desc.options``
        # for the type checker, because it is a different expression. Strict
        # mypy rejected the comprehension form for exactly that reason.
        mapping: dict[str, frozenset[str]] = {}
        for desc in SENSOR_DESCRIPTIONS:
            options = getattr(desc, "options", None)
            data_key = getattr(desc, "data_key", None)
            if options and data_key:
                mapping[data_key] = frozenset(options)
        _ENUM_OPTIONS = mapping
    return _ENUM_OPTIONS


def normalize_enum_states(data: dict[str, Any]) -> None:
    """Fold every enum-sensor value in ``data`` onto its declared options.

    #1739 (@awood-ops) — Home Assistant does not degrade an out-of-vocabulary
    enum state to "unavailable"; it refuses to add the entity at all, with
    ``Error adding entity … provides state value 'X', which is not in the list of
    options``. So a value that misses by case costs the whole sensor.

    This has to run on **every** path that reaches the entities, not only on a
    poll. The cache restore during setup hands a stored snapshot straight to the
    platforms so they show recorded values instead of sitting unknown, and it
    deliberately does not enrich — enrichment only runs on a poll that parsed
    vehicle data. Since ``VEHICLE_CACHE_VERSION`` has never been bumped, a
    snapshot written before a given normaliser existed is still loaded verbatim
    today. That combination is how an upper-case ``DISCONNECTED`` reached an
    options list of two lower-case tokens on 5.1.3, at setup, before any poll.

    Folding to ``None`` rather than guessing is deliberate: an unrecognised token
    means we do not know the state, and inventing one would be worse than an
    unavailable sensor. All five options lists are lower-case, which is checked
    by a test so this ``lower()`` cannot quietly start destroying a value.

    **Why the call site in the cache restore is a bare one-liner.** Two existing
    guards box that block in from both sides. One requires ``_redecide_stale`` to
    appear within six lines after the line that flags a snapshot as restored; the
    other within four lines before the line that publishes it, so that a reader
    of either end sees the re-decide. An explanatory comment at that call site
    pushes the re-decide out of one window or the other and fails a test, which
    is why the explanation lives here instead. Note also that those guards scan
    for their anchors across the whole module and skip only ``#`` comments — so
    prose must not quote either anchor verbatim, or the documentation becomes a
    phantom third site with no re-decide after it. That cost a run to find.

    The call also sits *before* the re-decide rather than after: the two touch
    disjoint fields (this one the five enum keys, that one only ``data_stale``),
    so the order is immaterial, and this way the re-decide stays adjacent to the
    line it guards. Do not "tidy" either of those back.
    """
    for key, allowed in _enum_options_by_data_key().items():
        value = data.get(key)
        if value is None:
            continue
        folded = str(value).strip().lower()
        data[key] = folded if folded in allowed else None


# #1917 — a batch channel hands us a FILE whose contents can be hours or days
# older than the delivery; every other channel reads the car through a live
# session. Both real tokens of that family carry this marker (``eu_data_act`` as
# the merge contributor, ``data_act_portal`` as the auth strategy), so matching
# the marker rather than listing tokens is what keeps a future variant covered.
#
# The asymmetry is deliberate: a new BATCH channel misread as live would weaken
# the guard below, while a new LIVE channel misread as batch would re-open the
# 82-hour verdict this exists to end. The marker catches the family that keeps
# growing variants, and anything unrecognised stays on the old path.
_BATCH_CHANNEL_MARKERS: Final[tuple[str, ...]] = ("data_act",)


def _has_live_contributor(data: dict[str, Any]) -> bool:
    """True when a channel other than a batch export supplied a value for this car.

    ``source_channel`` is the "+"-joined set of tokens that actually contributed
    (``cariad/_channel_merge.py``), so a merged car names every channel behind it.

    Absent, blank or not a string returns **False**, which keeps the behaviour
    that predates #1917: a car we cannot classify stays on the old path rather
    than being moved silently onto the new one.

    A held push source is not a live contributor either. It relays a reading
    that can be days old and never sets ``last_seen_at``, so counting it would
    let that anchor outvote the batch stamps on a car whose only read path is
    the batch, which is the very case the anchor must not decide. A
    gap-fill-only source (Tibber) neither: no capture stamp, no ``last_seen_at``.
    """
    raw = data.get("source_channel")
    if not isinstance(raw, str) or not raw.strip():
        return False
    return any(
        tok
        and not never_counts_as_live(tok)
        and not any(marker in tok for marker in _BATCH_CHANNEL_MARKERS)
        for tok in (part.strip().lower() for part in raw.split("+"))
    )


def _last_seen_is_live_clock(data: dict[str, Any]) -> bool:
    """True when ``last_seen_at`` is a live channel's clock rather than a batch one.

    #1917 (@tdrieshof, @InfObject) — the merge records which channel supplied
    the newest ``last_seen_at`` (``field_sources["last_seen_at"]``), so that is
    the evidence to ask. The set of contributors is only a proxy: a live channel
    that sent nothing but master data (a model name) made it say "live" while
    the clock still came from the EU Data Act portal.

    A usable owner (a non-blank string) decides: live unless it is a batch
    source, a held push source or a gap-fill-only source. With no usable owner
    (an old cache entry, a damaged value) it falls back to the contributor
    proxy, which is the behaviour from before the owner was consulted.
    """
    owners = data.get("field_sources")
    owner = owners.get("last_seen_at") if isinstance(owners, dict) else None
    if isinstance(owner, str) and owner.strip():
        tok = owner.strip().lower()
        return (
            tok not in _BATCH_SOURCES
            and not any(marker in tok for marker in _BATCH_CHANNEL_MARKERS)
            and not is_held_source(tok)
            and not never_counts_as_live(tok)
        )
    return _has_live_contributor(data)


# Stamps that exist for the diagnostics only (#1881). The age verdict takes the
# NEWEST stamp of the map, so a fresh climate stamp beside an 82 h odometer
# would make the whole car read as fresh. They stay in ``field_captured_ts``
# (the per-sensor ``data_captured_at`` attribute and the diagnostics dump read
# them) and are left out here.
_AGE_IGNORED_STAMPS = frozenset({"climatisation_state", "climatisation_reason"})


def _capture_age_basis(data: dict[str, Any]) -> tuple[float | None, str | None]:
    """``(age_seconds, basis_key)``: the capture age and the field that set it. (#1917)

    The age is exactly what :func:`_capture_age_s` documents; ``basis_key`` is
    the ``field_captured_ts`` key whose stamp produced it, or ``"last_seen_at"``
    when that clock decided (the live-clock branch where it is strictly newer
    than every stamp, and the fall-through that reads it). It is None when the
    age is None. Among equal ages the lexicographically smallest key wins, so
    the answer does not depend on dict order. Stamps left out of the age (a held
    push source's, :data:`_AGE_IGNORED_STAMPS`, unparseable ones) can never be
    the basis.
    """
    stamps = data.get("field_captured_ts")
    if isinstance(stamps, dict):
        # A stamp on a field a held push source owns dates a relayed dongle
        # reading, not the car's feed. Left in, the newest stamp would be that
        # reading after every trip and a feed frozen for days would read as
        # minutes old. Same reasoning as the dongle "Datenstand" note at the
        # fall-through below; judged by the field's CURRENT owner, because the
        # stamp map itself carries no channel.
        owners = data.get("field_sources")
        if isinstance(owners, dict):
            stamps = {
                k: v for k, v in stamps.items()
                if not is_held_source(owners.get(k))
            }
        stamps = {k: v for k, v in stamps.items() if k not in _AGE_IGNORED_STAMPS}
        # No emptiness test on the map itself: it would be redundant. An empty
        # map and a map whose every stamp is unparseable both yield an empty
        # ``ages``, and the guard below already falls through for that — a
        # mutation run proved the extra condition unreachable.
        ages = [
            (a, str(k)) for k, v in stamps.items()
            if (a := _age_s(v)) is not None
        ]
        if ages:
            # A future-dated stamp yields a NEGATIVE age, and a negative value
            # wins min() outright: one broken clock among seventy would silence
            # the verdict for the other sixty-nine. Measured before this guard
            # existed: {+6 h, 90 h, 95 h} answered -6.0 h, so data_stale read
            # false on a feed that had been frozen for four days.
            #
            # So the newest capture is taken from the stamps that are NOT in the
            # future. Only when EVERY stamp is future-dated does the negative
            # answer stand -- that is the deliberate #465 behaviour, where a car
            # whose clock runs ahead raises no false alarm, and it is kept
            # because then there is no sane stamp to prefer over it.
            sane = [t for t in ages if t[0] >= 0]
            # smallest age == newest capture; (age, key) orders an exact tie by
            # the smaller field key, so the field named for it is deterministic.
            stamp_age, stamp_key = min(sane) if sane else min(ages)

            # #1917 (@InfObject) — he diagnosed the remaining half himself and
            # his reading was right: on a car where the map holds ONE entry,
            # "newest entry of the map" and "oldest thing we know" are the same
            # number, and it beat a ``last_seen_at`` that was better evidence.
            # His car: one portal stamp for target_soc at ~82.5 h against a
            # ``last_seen_at`` of ~16.3 h from a live channel, so the verdict
            # dated the whole merged vehicle at 82 h.
            #
            # Why the map is mostly the batch clock: ``field_captured_ts`` is
            # written by the EU Data Act mapper for the values it asks to record
            # (battery level, odometer, range, target charge level, charging
            # and plug state, fuel level, closures and a few more). The climate
            # state and reason are stamped too (#1881) but are left out of the
            # age verdict above. The vw.de status mappers stamp their values
            # with the body's ``carCapturedTimestamp`` as well. While that live
            # channel contributes, the branch below compares those stamps with
            # the live clock like the others. After the channel stops answering,
            # ``reconcile`` carries its values forward. Of those, only the battery
            # level keeps its stamp (the car's own capture time, so it never makes
            # the car look fresher than it is); the other carried values lose
            # theirs and drop out of the map. Values a one-time export filled in
            # are a separate case and keep their stamp when carried (#1780).
            # ``last_seen_at`` is written by eight channels. So a stamp
            # from the map may only override ``last_seen_at`` when that clock is
            # itself batch; where a live channel contributed, the fresher of the
            # two wins. The original portal-only case is untouched, because
            # there every contributor is batch and the stamp still decides.
            #
            # Whether ``last_seen_at`` is a live clock is read from its recorded
            # owner, ``field_sources["last_seen_at"]`` (#1917, @tdrieshof): a
            # live channel that sent only master data must not turn a portal
            # date into a live one. Only a snapshot without a usable owner (an
            # old cache) falls back to the contributor set, which is a proxy
            # and no guarantee. ``reconcile`` keeps the owner with the value
            # when it carries or keeps ``last_seen_at``.
            #
            # Deliberately NOT done here, both from the same comment on #1917:
            # the map is not dropped (it is right for the case it was built
            # for), and the age THRESHOLD is not touched — that is the open half
            # of the original report, and mixing a correctness fix with a tuning
            # decision would make both harder to judge.
            if _last_seen_is_live_clock(data):
                live_age = _age_s(data.get("last_seen_at"))
                if (
                    live_age is not None and live_age >= 0
                    and stamp_age >= 0 and live_age < stamp_age
                ):
                    # strictly newer: on an exact tie the stamp field stays
                    return live_age, "last_seen_at"
            return stamp_age, stamp_key
    # ``data_captured_at`` is deliberately NOT consulted. It is written in
    # exactly one place -- the KWP2000 dongle (``plugandplay.py``) -- and that
    # client documents it as refreshing "only when the car is driven / on
    # ignition". Anchoring the verdict on it would flag every dongle car parked
    # longer than the threshold, which is a parked car rather than a frozen
    # feed: the indicator exists to say the feed broke, not that the owner took
    # the train. Prash's decision, 2026-10-28. The dongle still surfaces that
    # stamp as the per-sensor *Data captured at* attribute, where it answers the
    # question it can actually answer.
    seen_age = _age_s(data.get("last_seen_at"))
    return seen_age, ("last_seen_at" if seen_age is not None else None)


def _capture_age_s(data: dict[str, Any]) -> float | None:
    """Seconds since the car itself captured the data, or None.

    #1917 (@tdrieshof, @HeinMelissen) — this used to read ``last_seen_at`` and
    its own docstring called that "the car's own data was captured". Measured on
    a portal-only Audi Q6 e-tron: the car was at 38 %, Home Assistant showed
    56 %, and nothing said the reading was two days old. The old anchor read
    about 22 hours where the newest per-field capture read about 47.

    #1950 (@Adcad1970) — and this paragraph used to explain that gap WRONGLY, by
    saying ``last_seen_at`` is "when the delivery was last seen". It is not a
    delivery clock. Every writer of it in this tree takes a CAPTURE stamp and
    none takes a poll time: ``compute_connection_state``
    (``cariad/_util.py``, freshest ``carCapturedTimestamp`` across sub-objects),
    ``_eu_data_act.py`` (freshest per-point capture or the vehicle's own capture
    field, capped to the odometer's own capture by #529),
    ``_data_act_scraper.py``, ``skoda_official.py`` and
    ``_website_authproxy.py`` (advance-only to a supplementary channel's
    freshest read). What makes it the wrong clock for THIS verdict is which
    capture it is: the freshest stamp known for the car, from any of those
    sources, which can be hours newer than the values actually surfaced. So the
    verdict was anchored on a real capture time — just not on the capture time
    of the data it was judging.

    **The capture time was already in the snapshot.** ``field_captured_ts`` is a
    documented provenance map (see ``_PROVENANCE_MAPS``); it already supplies the
    per-sensor ``data_captured_at`` attribute and flips ``freshness_source`` from
    "dataset" to "point". The per-sensor attributes knew the capture time while
    the staleness verdict did not. This function now looks at it.

    Preference, best evidence first:

    1. the **newest** entry of ``field_captured_ts`` — "when did the car last
       capture anything". A carried-forward field keeps its OLD stamp, which is
       the point: if every field is carried forward, every stamp is old, the
       newest is old, and the verdict fires.
    2. ``last_seen_at`` — the car's freshest capture across channels, i.e. the
       previous behaviour, so a channel that records no per-field capture time
       is unchanged.

    ``data_captured_at`` is deliberately NOT a step in this chain; the comment at
    the fall-through says why a dongle's "Datenstand" must not decide this.

    Parsing is delegated to :func:`_age_s`, which handles both a ``datetime``
    and an ISO string and returns None for anything else — so a missing or
    unparseable stamp falls through to the next source rather than flagging.
    A future-dated OCU clock still raises no false alarm (#465), but it can no
    longer mask sane stamps beside it: among many stamps the future-dated ones
    are ignored, and the negative age only stands when every stamp is one.

    The logic lives in :func:`_capture_age_basis`, which also says WHICH field
    set the age (#1917); this function returns its age and nothing else.
    """
    return _capture_age_basis(data)[0]


def _freshest_capture_age(
    current: dict[str, Any], previous: Any,
) -> tuple[float | None, str | None, str | None]:
    """``(age_s, basis_field, basis_source)`` of the fresher of two snapshots. (#1917)

    #1431 — the previous (advance-only held) snapshot wins only when its age is
    known and strictly smaller than this poll's, or when this poll has none.
    The basis field and its source token (``field_sources[basis]``) are read
    from the SAME snapshot that won, so the repair never names a field of one
    snapshot with the age of the other. The source is None unless it is a
    non-blank string.
    """
    snap = current
    age, basis = _capture_age_basis(current)
    if isinstance(previous, dict):
        prev_age, prev_basis = _capture_age_basis(previous)
        if prev_age is not None and (age is None or prev_age < age):
            snap, age, basis = previous, prev_age, prev_basis
    owners = snap.get("field_sources")
    source = owners.get(basis) if isinstance(owners, dict) and basis else None
    if not (isinstance(source, str) and source.strip()):
        source = None
    return age, basis, source


def _is_selfhealing_poll_error(err: object) -> bool:
    """True for a poll error that must NOT be escalated to the public Error
    Reporter, because it self-heals and is not our bug.

    #2649 — the companion channel reads a real phone over the network: the phone
    asleep, the app backgrounded, the screen secured or the ADB connection gone
    are environmental, and the channel already backs off by itself. The same goes
    for a network error on the way to the add-on. A defect in OUR code raises its
    own type (ValueError, KeyError, a bare RuntimeError, …) and still reports.
    """
    from .companion.transport import CompanionTransportError  # noqa: PLC0415

    return isinstance(
        err,
        (
            CompanionTransportError,
            ClientConnectorError,
            ServerDisconnectedError,
            ClientPayloadError,
            TimeoutError,
        ),
    )

# v2.17.2 (#666) — how long an optimistically-set command value is held across
# polls before the backend state is trusted again. Long enough to cover a
# couple of poll cycles (VW reflects a command in ~10-60 s), short enough that a
# command that silently didn't take effect self-corrects within a few minutes.
_OPTIMISTIC_HOLD_SECONDS = 150.0

# Reverse-geocoded parking address (_compose_parking_location). Countries that
# write the street before the house number ("Main Street 12"); #2199 added "pl".
_ROAD_HOUSE_COUNTRIES = frozenset({"de", "at", "ch", "li", "pl"})
# #2199 — countries whose parking locality is the town, not the suburb or
# neighbourhood #1219 prefers, with the address as "<postcode> <town>, <street>".
_TOWN_FIRST_COUNTRIES = frozenset({"pl"})

# Minimum interval enforced by Audi/VW connector (Sekunden)
_CC_MIN_INTERVAL_S = 180
# #968 — after "Synchronise now", wait this long before re-reading the app: the
# app says the car takes "a few minutes" to answer.
_APP_SYNC_READBACK_S = 180.0


# Per-VIN failure tolerance before marking the vehicle unavailable.
# Pattern from `mitch-dc/volkswagen_we_connect_id` #215: a single failed
# poll should not flip every entity on the vehicle to "unavailable" because
# the VAG backend is intermittently flaky (especially weekends and during
# software maintenance windows). Three consecutive failures is the same
# threshold the official We Connect ID app uses before showing an offline
# state to the user.
_FAILURE_TOLERANCE = 3

# Stale-cache window: even after exceeding the failure tolerance, keep
# reporting the vehicle as available if we have data younger than this
# window. Pattern from `skodaconnect/homeassistant-myskoda` #731: users
# strongly prefer "old but visible" over "unavailable" — automations
# triggered by the last known state are still useful, and the user can see
# from `last_updated_at` that the data is stale. 6 hours covers normal
# weekend backend outages without serving truly outdated data.
_STALE_CACHE_WINDOW = timedelta(hours=6)

# v1.12.0 (#55) — Smart-Wake budget. The vehicle limits remote wake-ups
# per day (typically 3-5 depending on backend) to protect the 12V
# battery. After the limit, the car silently ignores wake requests until
# midnight (UTC). Soft-cap at 3 to leave headroom for emergencies + match
# what upstream CC-* maintainers documented as safe for their
# backends. Reset is per-VIN at UTC midnight.
_WAKE_BUDGET_PER_DAY = 3

# v1.13.0 (#63 Phase 3) — anti-double-click cooldown for wake_vehicle.
# 5 minutes between wake-up triggers per VIN. User clicking the wake
# button twice in 30s would otherwise blow through the day budget.
_WAKE_COOLDOWN = timedelta(minutes=5)

# v1.13.0 (#63 Phase 2) — per-VIN per-command-class lock timeout.
# Holds the lock no longer than this many seconds before falling back
# (typical CARIAD command roundtrip is 10-30s; 60s is a safe upper bound
# even for slow weekend backend windows).
_COMMAND_LOCK_TIMEOUT = 60.0


def _battery_soh_pct(cap: Any, nominal: Any) -> int | None:
    """Battery State of Health (%) = current max capacity / nameplate nominal, or
    None. Bounded to a plausibility band (0.6x..1.05x) so a per-entry nominal only
    applies to the car it actually fits: on a multi-car account the others get no
    SoH rather than a wrong one. VW ships no SoH field, so the nominal must come
    from the user (CONF_BATTERY_NOMINAL_KWH)."""
    if (
        isinstance(nominal, (int, float)) and not isinstance(nominal, bool)
        and nominal > 0
        and isinstance(cap, (int, float)) and not isinstance(cap, bool)
        and cap > 0
        and 0.6 * nominal <= cap <= 1.05 * nominal
    ):
        return round(cap / nominal * 100)
    return None


def evcc_charge_status(data: dict[str, Any]) -> str | None:
    """v2.22.0 — normalized IEC-61851 charge status for the evcc connector.

    evcc's custom-vehicle ``status`` reads only the FIRST character and raises
    on anything it doesn't recognise, so this returns strictly one of:
      ``"A"`` — unplugged, ``"B"`` — plugged (idle), ``"C"`` — charging.

    Returns ``None`` (field left unset → no phantom sensor) only for cars that
    report NO charging data at all (combustion). Any car with charging data
    always gets a valid A/B/C. See docs/EVCC.md.
    """
    if (
        data.get("plug_connected") is None
        and data.get("is_charging") is None
        and not data.get("charging_state")
    ):
        return None
    if data.get("is_charging") or data.get("charging_state") == "conservationCharging":
        return "C"
    if data.get("plug_connected"):
        return "B"
    return "A"


def entry_settings_fingerprint(
    data: Any | None, options: Any | None
) -> str:
    """v4.7.10 (#465, toglo) — a stable content hash of an entry's (data,
    options) pair, used by ``_async_update_listener`` to tell a coordinator-owned
    persistence write (rotated vw.de/MBB cookies+tokens, kickoff/state
    bookkeeping) apart from a genuine user options save. Sorted-key JSON so key
    order never matters; ``dict(...)`` coerces HA's read-only MappingProxy;
    ``default=str`` tolerates the odd non-JSON value; SHA-256 so no cookie or
    token material ever lingers in the stored fingerprint or a log line."""
    try:
        blob = json.dumps(
            {"data": dict(data or {}), "options": dict(options or {})},
            sort_keys=True, default=str,
        )
    except (TypeError, ValueError):
        blob = repr((sorted(dict(data or {}).items(), key=lambda kv: kv[0]),
                     sorted(dict(options or {}).items(), key=lambda kv: kv[0])))
    return hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def _self_update_entry(
    coordinator: Any, *, data: Any | None = None, options: Any | None = None
) -> None:
    """v4.7.10 (#465, toglo) — the single funnel for EVERY coordinator-owned
    entry write. It records the fingerprint of the resulting (data, options)
    state BEFORE the write so ``_async_update_listener`` recognises our own
    write and skips its settings-changed refresh. Without this, each poll's
    cookie/token rotation looked like a user settings save -> the listener
    called ``async_request_refresh`` -> the next poll rotated again -> a
    self-sustaining ~10-16 s refresh loop that hammered identity.vwgroup.io
    and flip-flopped the Datenquelle sensors. Race-free: HA fires update
    listeners as tasks AFTER the write, so every pending listener observes
    this final state and matches (last write wins). Args mirror
    ``async_update_entry``: pass ``data`` and/or ``options``; whichever is
    omitted is left untouched (its current value seeds the fingerprint)."""
    # Module-level on purpose: the kickoff/persist paths are exercised in tests
    # through SimpleNamespace stand-ins for ``self`` that carry no methods.
    entry = coordinator.entry
    # getattr: test stand-ins for ``entry`` may carry only ``data``.
    new_data = getattr(entry, "data", {}) if data is None else data
    new_options = getattr(entry, "options", {}) if options is None else options
    coordinator._self_entry_write_fp = entry_settings_fingerprint(new_data, new_options)
    kwargs: dict[str, Any] = {}
    if data is not None:
        kwargs["data"] = data
    if options is not None:
        kwargs["options"] = options
    coordinator.hass.config_entries.async_update_entry(entry, **kwargs)


class VagConnectCoordinator(DataUpdateCoordinator):
    """Coordinates vehicle data read from the brand app on the companion phone.

    update_interval=None — polling is handled by _poll_loop(), not HA scheduler.
    Updates flow: companion client → _poll_loop → async_set_updated_data → Entities.
    """

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        """Initialise coordinator."""
        self.entry = entry
        self._started = False
        self._was_available: bool = True  # tracks availability for log_when_unavailable
        self._cariad_client: Any = None
        # v4.7.10 (#465, toglo) — fingerprint of the (data, options) state of the
        # LAST entry write WE originated (via ``_self_update_entry``). The update
        # listener compares the live entry against this and skips its
        # settings-changed refresh when they match, so our own
        # persistence writes can't drive a self-sustaining refresh loop. None
        # until we've written once; never cleared (a genuine user change yields a
        # different fingerprint, so a stale value can never suppress a real save).
        self._self_entry_write_fp: str | None = None

        # v1.25.0 PR-D Phase 1A: command dispatcher owns lock-map +
        # wake-cooldown state. Coordinator delegates lock acquisition
        # + cooldown checks through the dispatcher. See
        # ``_command_dispatcher.py`` module docstring for refactor plan.
        from ._command_dispatcher import CommandDispatcher  # noqa: PLC0415
        self._dispatcher = CommandDispatcher(self)

        # Thread-safe dict for vehicle data
        self.vehicles: dict[str, Any] = {}
        self._vehicles_lock = threading.Lock()
        # v2.17.2 (#666) — optimistic-command hold: {vin: {key: (value, expiry)}}.
        # Keeps an optimistically-set value in place across polls until the
        # backend confirms it or the window elapses, so a command's UI effect
        # doesn't snap back for the ~10-60 s VW takes to reflect it.
        self._optimistic_hold: dict[str, dict[str, tuple[Any, float]]] = {}

        # Per-VIN poll success tracking — entities use this for availability
        # so a single failing vehicle doesn't blank out the others.
        self.vehicle_success: dict[str, bool] = {}
        # Per-VIN consecutive-failure counter (v1.8.7). Reset to 0 on every
        # successful poll. Used by ``is_vehicle_available`` to apply
        # ``_FAILURE_TOLERANCE`` before flipping availability — prevents
        # single-poll flicker from breaking automations.
        self.vehicle_failure_count: dict[str, int] = {}

        # Per-VIN timestamp of the last successful poll (v1.8.7). Used by
        # ``is_vehicle_available`` together with ``_STALE_CACHE_WINDOW`` to
        # keep entities visible during transient backend outages. Also
        # exposed in diagnostics so users can see how stale the cached
        # state is.
        self.vehicle_last_good_at: dict[str, datetime] = {}
        # v2.15.5 — ABRP (A Better Routeplanner) per-VIN last-successfully-
        # sent telemetry fingerprint. The "ABRP data changed" binary sensor
        # is ON when the current telemetry fingerprint differs from this; the
        # abrp_send service writes the fresh fingerprint here on a 200 so the
        # sensor flips back OFF (idempotent automation trigger). Empty until
        # the first successful send for a VIN.
        self.abrp_last_sent_fingerprint: dict[str, tuple[Any, ...]] = {}

        # Spritmonitor.de charging log (spritmonitor_push.py). Created on the
        # first poll that finds a car switched on in the options; None until
        # then, so an entry that never uses it keeps no state and makes no call.
        self._spritmonitor: Any = None

        # Reverse-geocoding cache: {(round(lat,3), round(lon,3)): result}
        self._geocode_cache: dict[tuple[float, float], dict[str, str | None]] = {}

        # v1.9.0 — Error Reporter ring buffer (last 20 captured exceptions).
        # Surfaced via the ``error_reporter_count`` sensor and the
        # ``error_reporter_findings`` HA repair issue. Bounded so memory
        # and the diagnostics export size stay predictable.
        self.error_buffer: ErrorRingBuffer = ErrorRingBuffer()

        # b14 (experimental) — state-transition detector feeding the named-trigger
        # platform (trigger.py). No-op until a trigger subscribes; fed ONLY on the
        # real data push (async_set_updated_data(data), not the optimistic echoes).
        from .trigger_detect import VehicleTransitionDetector  # noqa: PLC0415

        self._transition_detector = VehicleTransitionDetector()

        # update_interval=None: no HA-level polling
        # Updates arrive reactively via _on_cc_update → async_set_updated_data
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=None,
        )

    def register_transition_listener(
        self,
        event_key: str,
        vin: str | None,
        callback: Callable[[dict[str, Any]], None],
    ) -> Callable[[], None]:
        """b14 (experimental) — subscribe to a vehicle state-transition event
        (e.g. ``started_charging``), optionally scoped to one VIN. Used by the
        named-trigger platform; returns an unsubscribe callable."""
        return self._transition_detector.register(event_key, vin, callback)

    async def async_setup(self) -> bool:
        """Set up the phone. Any error is logged and reported as a failed setup."""
        try:
            return await self._async_connect_phone()
        except Exception as err:  # noqa: BLE001
            # The message can carry the phone's address, so only the class (and
            # the names an ImportError failed on, #1858) goes to the log.
            _detail = ""
            if isinstance(err, ImportError):
                _parts = [p for p in (err.name, getattr(err, "name_from", None)) if p]
                if _parts:
                    _detail = " [failed import: " + " -> ".join(_parts) + "]"
            _LOGGER.error(
                "MyCupra Connect setup failed: %s%s", type(err).__name__, _detail
            )
            return False

    async def _async_connect_phone(self) -> bool:
        """Connect to the phone and prepare the first read."""
        import time  # noqa: PLC0415

        from .companion import CompanionClient  # noqa: PLC0415
        from .const import (  # noqa: PLC0415
            CONF_ADB_HOST,
            CONF_ADB_PORT,
            CONF_VIN,
            DEFAULT_ADB_PORT,
        )

        from .const import (  # noqa: PLC0415
            CONF_COMPANION_ADDON_TOKEN,
            CONF_COMPANION_AGENT_TOKEN,
            CONF_COMPANION_CLOSE_APP,
            CONF_COMPANION_READ_CHARGE_DETAIL,
            CONF_COMPANION_READ_CLIMATE_DETAIL,
            CONF_COMPANION_READ_CLIMATE_SETTINGS,
            CONF_COMPANION_READ_DEPARTURE_TIMES,
            CONF_COMPANION_READ_CHARGING_LOCATIONS,
            CONF_COMPANION_READ_DRIVING_DATA,
            CONF_COMPANION_READ_PARKING_POSITION,
            CONF_COMPANION_READ_VEHICLE_HEALTH,
            CONF_COMPANION_USE_ADDON,
            CONF_COMPANION_USE_RELAY,
            CONF_COMPANION_WAKE_SLEEP,
        )

        brand = self.entry.data[CONF_BRAND]

        def _companion_opt(key: str) -> bool:
            """Companion opt-ins are set at setup and editable in options."""
            return bool(
                self.entry.options.get(key, self.entry.data.get(key, False))
            )

        # v4.4.0 (#968) — each deeper nav path carries its own opt-in, so a
        # user who wants the odometer does not silently also get a walk
        # through the navigation screens for the parking position.
        _nav_opt_ins = {
            name
            for name, key in (
                ("charge_detail", CONF_COMPANION_READ_CHARGE_DETAIL),
                ("vehicle_health", CONF_COMPANION_READ_VEHICLE_HEALTH),
                ("climate_detail", CONF_COMPANION_READ_CLIMATE_DETAIL),
                ("climate_settings", CONF_COMPANION_READ_CLIMATE_SETTINGS),
                ("departure_times", CONF_COMPANION_READ_DEPARTURE_TIMES),
                ("charging_locations", CONF_COMPANION_READ_CHARGING_LOCATIONS),
                ("driving_data", CONF_COMPANION_READ_DRIVING_DATA),
                ("parking_position", CONF_COMPANION_READ_PARKING_POSITION),
            )
            if _companion_opt(key)
        }
        # v4.4.0 (#968) — relay mode: the phone's agent app calls US. Build
        # its broker before the client so the endpoint is live by the time
        # the first poll waits for the agent to check in.
        _relay_broker = None
        if bool(self.entry.data.get(CONF_COMPANION_USE_RELAY, False)):
            from .companion.relay import register_relay  # noqa: PLC0415

            _relay_broker = register_relay(
                self.hass,
                self.entry.entry_id,
                str(self.entry.data.get(CONF_COMPANION_AGENT_TOKEN, "") or ""),
            )
        self._cariad_client = CompanionClient(
            brand=brand,
            vin=self.entry.data[CONF_VIN],
            host=self.entry.data[CONF_ADB_HOST],
            port=self.entry.data.get(CONF_ADB_PORT, DEFAULT_ADB_PORT),
            adbkey_path=self.hass.config.path(".storage", "mycupra_connect_adbkey"),
            time_fn=time.monotonic,
            # v4.4.0 — options THEN data (the convention elsewhere in this
            # file). The Options flow writes to entry.options, so reading
            # only entry.data left both companion toggles inert unless they
            # had been set during initial setup — a user who ticked "read
            # charge detail" afterwards saw nothing happen (#968).
            read_charge_detail=_companion_opt(CONF_COMPANION_READ_CHARGE_DETAIL),
            wake_sleep=_companion_opt(CONF_COMPANION_WAKE_SLEEP),
            close_app=_companion_opt(CONF_COMPANION_CLOSE_APP),
            lock_allowed=self.companion_lock_allowed,
            # #968 — when set, host/port above address the ADB Bridge
            # add-on rather than the phone (Android 11+ wireless debugging
            # needs the real adb binary, which the add-on bundles).
            use_addon=bool(
                self.entry.data.get(CONF_COMPANION_USE_ADDON, False)
            ),
            addon_token=str(
                self.entry.data.get(CONF_COMPANION_ADDON_TOKEN, "") or ""
            ),
            relay_broker=_relay_broker,
            nav_opt_ins=_nav_opt_ins,
        )
        # v2.26.0 (ckomma #21) — re-apply a rate-limit backoff persisted
        # before a restart, so an account lockout is not cleared just by
        # restarting HA.
        from .const import (  # noqa: PLC0415
            CONF_COMPANION_LAST_WRITE_AT,
            CONF_COMPANION_RATE_LIMIT_UNTIL,
        )
        _rl = self.entry.data.get(CONF_COMPANION_RATE_LIMIT_UNTIL)
        if _rl and hasattr(self._cariad_client, "restore_rate_limit"):
            self._cariad_client.restore_rate_limit(float(_rl))
        # Likewise the last command time, so a restart cannot shorten the
        # minimum gap between commands.
        _lw = self.entry.data.get(CONF_COMPANION_LAST_WRITE_AT)
        if _lw and hasattr(self._cariad_client, "restore_last_write"):
            self._cariad_client.restore_last_write(float(_lw))

        from homeassistant.helpers.storage import Store  # noqa: PLC0415

        # Restore the last-known-good vehicle snapshot so
        # entities show their recorded values immediately on restart (not
        # "unknown" until the first poll completes), and a first-poll outage
        # still has a cache to fall back to. Best-effort; never blocks setup.
        from homeassistant.helpers.json import JSONEncoder  # noqa: PLC0415
        from .cariad.vehicle_cache import (  # noqa: PLC0415
            VEHICLE_CACHE_VERSION,
            strip_held,
            vehicle_cache_key,
        )
        self._vehicle_store: Store[dict[str, Any]] = Store(
            self.hass,
            VEHICLE_CACHE_VERSION,
            vehicle_cache_key(self.entry.entry_id),
            encoder=JSONEncoder,
        )
        try:
            cached = await self._vehicle_store.async_load()
        except Exception:  # noqa: BLE001
            cached = None
        _identity_ok = True
        if isinstance(cached, dict):
            from .cariad.vehicle_cache import account_identity_hash  # noqa: PLC0415
            # #1878 — only resurrect the VEHICLE snapshot (SoC / position / …)
            # when it belongs to THIS entry's current account. A reauth onto a
            # different account keeps the same entry id, so the stored snapshot
            # would otherwise carry the old account's values. Discard ONLY on a
            # present-and-different stored fingerprint; an absent one (a pre-#1878
            # snapshot) is kept and backfilled on the next save, so no existing
            # cache is wiped once on upgrade.
            from .const import CONF_VIN  # noqa: PLC0415
            _stored_identity = cached.get("identity_hash")
            _current_identity = account_identity_hash(
                self.entry.data.get(CONF_VIN)
            )
            if _stored_identity is not None and _stored_identity != _current_identity:
                _identity_ok = False
                _LOGGER.info(
                    "MyCupra Connect: discarding the cached vehicle snapshot "
                    "for %s — it belongs to a different account than this "
                    "re-authenticated entry (#1878).", brand,
                )
        if _identity_ok and cached and isinstance(cached.get("vehicles"), dict):
            _restored_vins: list[str] = []
            with self._vehicles_lock:
                for vin, vdata in cached["vehicles"].items():
                    if vin == "_meta" or vin in self.vehicles:
                        continue
                    if isinstance(vdata, dict):
                        # A held push value never comes back from the vehicle
                        # cache: the hold's own store is its only keeper, with
                        # its real capture time and an expiry. A still-fresh
                        # reading is merged again on the first read that brings
                        # data (a held value never fills a failed or empty
                        # read); an expired one, or one whose link was removed,
                        # is simply gone.
                        restored = dict(strip_held(vdata))
                        restored["_restored"] = True
                        restored["_poll_failed"] = False
                        normalize_enum_states(restored)  # #1739 — see docstring
                        self._redecide_stale(restored)
                        self.vehicles[vin] = restored
                        _restored_vins.append(vin)
            # #6 — seed the last-known-good time from the snapshot's own save
            # time so the availability gate tolerates a first failed poll after
            # a restart instead of blanking every entity, even though a valid
            # cached snapshot is loaded (entity_base requires last_good).
            self._seed_last_good_from_snapshot(cached.get("saved_at"), _restored_vins)
            self._seed_companion_synced_at(_restored_vins)
            _LOGGER.debug(
                "MyCupra Connect portal-safety: restored %d cached vehicle(s) "
                "for %s", len(self.vehicles), brand,
            )

        await self._cariad_client.authenticate()
        vins = await self._cariad_client.get_vehicles()
        # #1628 — a car no longer served by this entry leaves the snapshot.
        self._prune_absent_vehicles(set(map(str, vins)), brand)

        # Skip vehicles the user has disabled in HA.
        vins = self._active_vins(vins)
        # Opt-in held push source: loaded before the first read, so a
        # still-fresh reading is merged on that read already. It starts
        # listening only at the end, once this setup has succeeded.
        await self._async_setup_drivepulse_hold()
        # #968 companion startup — a companion read is a full app-screen walk
        # (plus every enabled nav-read opt-in), so awaiting it here held
        # config-entry setup, and HA startup, open for minutes. Setup only
        # connects + enumerates; the restored snapshot (or a bare placeholder
        # on a first-ever setup) stands until the poll loop's immediate first
        # read in the background.
        self._seed_companion_placeholders(vins)

        self._started = True
        found = len(self.vehicles)
        _LOGGER.info("MyCupra Connect: setup complete — %d vehicle(s)", found)

        # #968 companion startup — setup skipped the first read, so the first
        # tick runs at once, but only after setup itself has returned.
        self.hass.async_create_background_task(
            self._poll_loop(first_immediate=True),
            f"{DOMAIN}_poll",
            eager_start=False,
        )
        # #968 — the entry also asks the car itself for fresh data, on its
        # own clock (the poll above only re-reads the app).
        self._companion_background_task(
            self._companion_app_sync_loop(), f"{DOMAIN}_app_sync"
        )
        if found > 0:
            # Only a setup that succeeded is ever shut down again, so only
            # that one may register bus listeners.
            self._start_drivepulse_hold()
        return found > 0

    # Provenance marker of the original project (its-me-prash), kept as it was.
    _PROVENANCE_WATCHDOG = "watchdog_silentauth_provenance_n2vpw9c3_2026"

    def _primary_channel_name(self) -> str:
        """v2.15.0b1 (C1) — label for the primary channel, for merge provenance.

        The primary is the command-capable (or first-configured) channel; it
        stays highest priority in the merge so read-only supplementary channels
        only ever fill gaps."""
        # The companion reads the brand's app, not its cloud: name the
        # transport (ADB / relay) the client reports, never the brand.
        token = getattr(self._cariad_client, "_source_channel", None)
        return token if isinstance(token, str) and token else "companion_adb"

    def _compute_channel_status(
        self, vin: str, data: dict[str, Any]
    ) -> dict[str, dict[str, Any]]:
        """Per-source connectivity status for the connectivity binary_sensors: for
        each armed data channel, whether it is currently contributing values
        (active) vs armed-but-idle (standby), how many readings it owns of the total,
        and when it last contributed."""
        field_sources = data.get("field_sources")
        if not isinstance(field_sources, dict):
            field_sources = {}
        last = getattr(self, "_channel_last_active", None)
        if not isinstance(last, dict):
            last = {}
            self._channel_last_active = last
        vin_last: dict[str, str] = last.setdefault(vin, {})
        token = self._primary_channel_name()
        # #2826 (donjo3) — the merged snapshot keeps the last companion readings
        # as last-known-good, so provenance alone keeps this source "active" for
        # hours after the phone dropped off the add-on. Tie it to the live link.
        n = sum(1 for t in field_sources.values() if t == token)
        if n and not self._companion_adb_live():
            n = 0
        if n:
            vin_last[token] = datetime.now(tz=timezone.utc).isoformat()
        return {
            token: {
                "armed": True, "failover": False, "active": n > 0,
                "active_values": n, "total_values": len(field_sources),
                "last_active": vin_last.get(token),
            }
        }

    def _reconcile_connectivity_entities(self) -> None:
        """Prune stale per-source connectivity binary_sensors from the registry.

        The connectivity sensors are created dynamically, one per armed read channel
        (unique_id ``{vin}_connectivity_{token}`` — see ``VagSourceConnectivity
        Sensor``). When an account's channel set changes across versions or a
        reconfigure — e.g. an EU-Data-Act *token*-path primary whose channel label
        differs from an earlier build's ``eu_data_act`` — the old sensor is never
        re-created and lingers in the registry forever as a permanent
        ``unknown``/``unavailable`` leftover the user has to delete by hand (#1340,
        cyrano330). This removes any ``{vin}_connectivity_{token}`` entity whose
        ``token`` is not in the vehicle's CURRENT ``channel_status`` (the exact keys
        the sensors are built from). Conservative + fail-soft: a VIN with no
        channel_status yet (its poll hasn't produced one) is skipped, so a sensor
        whose validity we cannot determine is never removed. Scoped to THIS config
        entry, so it can never touch another integration or a second VAG entry.
        """
        try:
            from homeassistant.helpers import (  # noqa: PLC0415
                entity_registry as er,
            )

            registry = er.async_get(self.hass)
            entries = er.async_entries_for_config_entry(
                registry, self.entry.entry_id
            )
            for vin, vdata in list((self.vehicles or {}).items()):
                cs = (
                    vdata.get("channel_status") if isinstance(vdata, dict) else None
                )
                if not isinstance(cs, dict) or not cs:
                    continue  # valid set unknown for this VIN → prune nothing
                valid = {f"connectivity_{token}" for token in cs}
                from .const import vehicle_unique_id  # noqa: PLC0415

                base = vehicle_unique_id(vin, "", companion=True)
                prefix = f"{base}connectivity_"
                for entry in entries:
                    uid = entry.unique_id or ""
                    if not uid.startswith(prefix):
                        continue
                    key = uid[len(base):]  # "{vin}_" → "connectivity_{token}"
                    if key in valid:
                        continue
                    _LOGGER.info(
                        "MyCupra Connect: removing orphaned connectivity entity "
                        "%s (that read channel is no longer armed for this "
                        "account)", entry.entity_id,
                    )
                    try:
                        registry.async_remove(entry.entity_id)
                    except Exception:  # noqa: BLE001 — keep pruning the rest
                        pass
        except Exception:  # noqa: BLE001 — housekeeping must never break the poll
            return

    def _self_update_entry(
        self, *, data: Any | None = None, options: Any | None = None
    ) -> None:
        """See the module-level ``_self_update_entry``."""
        _self_update_entry(self, data=data, options=options)

    async def _async_setup_drivepulse_hold(self) -> None:
        """Load the opt-in held push source, if a car is linked. Does not listen yet.

        Must run before the first read: a restored snapshot has its held values
        stripped (see ``async_setup``), and the hold is what puts a still-fresh
        one back on the first read that brings data. Without a link this does
        nothing at all, so an entry that never opted in is untouched. Fail-soft:
        a problem here costs the supplementary values, never the setup.

        Loading and listening are two steps on purpose, see
        ``_start_drivepulse_hold``.
        """
        from .const import CONF_DRIVEPULSE_LINKS, DRIVEPULSE_HOLD_S  # noqa: PLC0415

        await self._async_stop_drivepulse_hold()
        links = (self.entry.data or {}).get(CONF_DRIVEPULSE_LINKS)
        if not isinstance(links, dict) or not links:
            return
        try:
            from .held_push import DrivePulseHold  # noqa: PLC0415

            hold = DrivePulseHold(
                self.hass, self.entry.entry_id, links, DRIVEPULSE_HOLD_S
            )
            await hold.async_load()
            self._drivepulse_hold: Any = hold
        except Exception as err:  # noqa: BLE001
            self._drivepulse_hold = None
            _LOGGER.debug(
                "held push source setup skipped (%s)", type(err).__name__
            )

    def _start_drivepulse_hold(self) -> None:
        """Start listening for trip events. Called only once setup has succeeded.

        A setup that fails is retried by Home Assistant with a NEW coordinator,
        and the failed one is never shut down. A listener registered before the
        outcome is known would stay behind, one more per retry, all of them
        writing the same store. A hold that was only loaded holds nothing open.
        """
        hold = getattr(self, "_drivepulse_hold", None)
        if hold is None:
            return
        try:
            hold.async_start()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "held push source could not start listening (%s)",
                type(err).__name__,
            )

    async def _async_stop_drivepulse_hold(self) -> None:
        """Stop the held push source and write what is still waiting.

        Used on shutdown, on reload and before a re-setup. Never raises.

        When the link is gone by now (removing it reloads the entry, which
        lands here) the readings are discarded instead and the store file is
        deleted, so unlinking leaves nothing of the foreign device behind.
        """
        from .const import CONF_DRIVEPULSE_LINKS  # noqa: PLC0415

        hold = getattr(self, "_drivepulse_hold", None)
        self._drivepulse_hold = None
        if hold is None:
            return
        try:
            if (self.entry.data or {}).get(CONF_DRIVEPULSE_LINKS):
                await hold.async_stop()
            else:
                await hold.async_discard()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass

    def _drop_stale_held_in_place(self, vin: str) -> None:
        """Apply ``_without_stale_held`` to the snapshot on record for *vin*.

        For the paths that leave ``self.vehicles[vin]`` untouched and publish
        it again as it is (a refresh that failed or brought no data).
        """
        current = (getattr(self, "vehicles", None) or {}).get(vin)
        if not isinstance(current, dict):
            return
        cleaned = self._without_stale_held(vin, current)
        if cleaned is not current:
            with self._vehicles_lock:
                self.vehicles[vin] = cleaned

    def _held_supplier(self, vin: str) -> "tuple[str, Any] | None":
        """The held push supplier for *vin*, or ``None`` when nothing fresh is held.

        Returns ``None`` far more often than not, on purpose: the supplier is
        only offered while a linked device's reading is inside the hold time,
        so the merge of an unlinked car, or of a linked one whose dongle has
        been silent, is the merge it always was.

        The drivetrain flags come from the snapshot already on record, never
        from the held reading itself: a generic dongle cannot tell which energy
        store a level belongs to, so fuel is only passed on to a car already
        known to burn it and state of charge only to one known to have a pack.
        """
        hold = getattr(self, "_drivepulse_hold", None)
        if hold is None:
            return None
        try:
            if not hold.has_fresh(vin):
                return None
        except Exception:  # noqa: BLE001
            return None
        # Imported before the coroutine exists: an import that failed after it
        # was created would leave a coroutine nobody awaits.
        from .cariad._drivepulse_source import CHANNEL  # noqa: PLC0415

        current = (getattr(self, "vehicles", None) or {}).get(vin) or {}
        has_battery = bool(current.get("has_battery"))
        has_combustion = bool(current.get("has_combustion"))

        async def _read() -> VehicleData | None:
            try:
                held: VehicleData | None = hold.vehicle_data(
                    vin, has_battery=has_battery, has_combustion=has_combustion
                )
            except Exception:  # noqa: BLE001 - never sink the poll
                return None
            return held

        return (CHANNEL, _read())

    def _without_stale_held(
        self, vin: str, snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        """Drop held push values from a snapshot about to be shown again.

        The paths that re-publish the last snapshot (a failed or empty poll) do
        not run ``reconcile``, so nothing there would ever remove a held value.
        While the hold still has a fresh reading for this car the value stays,
        like every other "old but visible" one; once the hold time is over or
        the link is gone it must not linger for as long as the outage lasts.
        Returns the very same object when there is nothing to drop.
        """
        hold = getattr(self, "_drivepulse_hold", None)
        if hold is not None:
            try:
                if hold.has_fresh(vin):
                    return snapshot
            except Exception:  # noqa: BLE001
                pass
        from .cariad.vehicle_cache import strip_held  # noqa: PLC0415

        return strip_held(snapshot)

    async def _merge_supplementary(self, vin: str, primary: VehicleData) -> VehicleData:
        """v2.15.0b1 (C1) — union armed supplementary read-only channels onto
        the primary snapshot. No-op (returns ``primary`` unchanged) when no
        supplementary channel is armed, so single-channel polling is untouched.
        Fail-soft: any merge error keeps the primary — a read-only fallback must
        never sink the poll, and command routing is never touched."""
        from .cariad._channel_merge import annotate_provenance  # noqa: PLC0415

        origin = self._primary_channel_name()
        # Opt-in held push source (a linked DrivePulse device), only when a fresh
        # reading is actually held for this car.
        # Looked up with getattr because the tests bind this method to minimal
        # stubs that carry only what the merge used before.
        held_reader = getattr(self, "_held_supplier", None)
        held_supplier = held_reader(vin) if held_reader is not None else None
        if held_supplier is None:
            # v2.18.0 (B2) — no supplementary channel to union, but the reading
            # still has an origin. Record it so a single-channel car can name
            # its source like everyone else; nothing else about the snapshot is
            # touched.
            return annotate_provenance(origin, primary)
        from .cariad._channel_merge import gather_and_merge  # noqa: PLC0415
        try:
            merged = await gather_and_merge(
                origin, primary, [held_supplier],
                preferred=None,
                outcomes=None,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "C1 supplementary merge failed for %s — keeping primary: %s",
                mask_vin(vin), type(err).__name__,
            )
            # If the failure came before the gather, nobody awaited the
            # held reader; close it so it does not surface as a warning.
            try:
                held_supplier[1].close()
            except Exception:  # noqa: BLE001
                pass
            # Still attribute what we did get — losing provenance exactly when
            # a channel misbehaves is when it's most worth having.
            return annotate_provenance(origin, primary)
        # v4.7.10 (#465, toglo) — when every supplier failed or returned nothing,
        # gather_and_merge hands back the bare primary with no provenance, and the
        # rare all-default merge leaves source_channel None too. A healthy cycle
        # (no-suppliers branch above, or a contributing merge) always names an
        # origin, so leaving it None here flip-flopped the per-source/Datenquelle
        # sensor between polls. Attribute it to the primary channel like every
        # other single-channel reading.
        if getattr(merged, "source_channel", None) is None:
            merged = annotate_provenance(origin, merged)
        if getattr(primary, "no_data", False) and merged is not primary:
            # The primary brought nothing and the held source is the only one
            # that did. A dongle reading is not a contact with the car, so it
            # never stands in for a read that failed: the poll stays the empty
            # one it was. This also covers a car seen for the first time, where
            # the caller has no last snapshot to fall back to and would take
            # the merged result as a success. A gap-fill-only source (Tibber)
            # is not a contact with the car either: it hands over its last
            # known values, which can be days old on a parked car.
            _toks = [
                t for t in str(getattr(merged, "source_channel", "") or "").split("+")
                if t
            ]
            if _toks and all(never_counts_as_live(t) for t in _toks):
                merged = annotate_provenance(self._primary_channel_name(), primary)
        if merged is not primary:
            # The held source was the only other channel. A car without a
            # supplementary channel keeps the drivetrain flags its client set:
            # the no-suppliers branch above never re-derives them. Going
            # through the merge does, and a linked dongle must not be the
            # reason a car is classified differently, so the primary's flags
            # go back on. Linking then classifies exactly as not linking does.
            for _flag in (
                "has_battery", "has_combustion", "is_electric", "is_hybrid",
            ):
                setattr(merged, _flag, getattr(primary, _flag))
        return merged

    def _seed_companion_placeholders(self, vins: list[str]) -> None:
        """#968 companion startup — give every companion VIN a vehicle dict by
        the time setup returns, without reading the phone.

        A restored last-known-good snapshot is left untouched. On a first-ever
        setup (no cache) a bare placeholder carrying only the VIN is seeded so
        setup does not raise NotReady; data-gated entities simply spawn on the
        first poll. ``vehicle_success`` is deliberately not set: nothing was read.
        """
        with self._vehicles_lock:
            for vin in vins:
                if not self.vehicles.get(vin):
                    self.vehicles[vin] = {
                        "vin": vin,
                        "_client": self._cariad_client,
                        "_poll_failed": False,
                    }

    async def _poll_loop(self, first_immediate: bool = False) -> None:
        """Background polling loop — runs independently of HA scheduler.

        Re-reads scan_interval from entry.options on every iteration so that
        Options-Flow changes take effect without a full integration reload.

        Nightly reduction (22:00–05:00): doubles the polling interval to reduce
        API calls and avoid rate limits during low-activity hours.

        #968 companion startup — ``first_immediate`` skips the sleep before the
        first iteration only (companion entries, whose setup read is deferred).
        """
        self._bind_companion_poll_to_entry()
        while self._started:
            # Re-read interval every iteration — picks up Options-Flow changes live
            interval_s = max(
                int(
                    self.entry.options.get(CONF_SCAN_INTERVAL)
                    or self.entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ) * 60,
                _CC_MIN_INTERVAL_S,
            )
            # Nightly reduction: double interval between 22:00 and 05:00 to cut
            # overnight cloud API calls. The local ADB companion channel has no
            # cloud quota, so the doubling only earns its keep there when its
            # wake/sleep opt-in is on (a slower night cadence then also halves
            # overnight phone-screen wakes). With a dedicated always-awake
            # companion phone it just stales the local data, so skip it (#1552).
            hour = datetime.now().hour
            nightly = hour >= 22 or hour < 5
            if nightly and not self._companion_skips_nightly_reduction():
                interval_s = interval_s * 2
                _LOGGER.debug("Nightly reduction active — interval doubled to %ds", interval_s)
            # #968 companion startup — setup skipped the inline read, so the
            # first tick reads now instead of an interval after the restart.
            if first_immediate:
                first_immediate = False
            else:
                await asyncio.sleep(float(interval_s))
            if not self._started:
                break
            try:
                # Lazy-initialise per-VIN tracking so tests bypassing __init__ work.
                if not hasattr(self, "vehicle_success"):
                    self.vehicle_success = {}
                # #1434 — this background loop is the actual periodic
                # driver (update_interval is None; _async_update_data is not the
                # periodic path here), so it needs its own _active_vins() filter.
                # Without it, a vehicle the user disabled in HA keeps being polled
                # forever by this loop even though _async_update_data() already
                # skips it correctly.
                vins = self._active_vins(list(self.vehicles.keys()))
                # #968 — refresh the ADB Bridge add-on's /health phases on the
                # same cadence, before the read. The add-on answers /health even
                # with no phone connected, so the "Companion add-on status" sensor
                # shows the pairing phase while a not-yet-paired car's read fails.
                # No-op for every entry that does not reach the phone through the
                # add-on, and it never raises.
                await self._refresh_companion_addon_status()
                # #584 — capture the client up front. A Reconfigure unload nulls
                # self._cariad_client, and any await above (sleep / watchdog /
                # capability refresh) yields long enough for that to land mid-cycle;
                # the gather below would then raise "'NoneType' object has no
                # attribute 'get_status'". _async_update_data already guards this
                # way; the background poll loop needs the same. Skip this cycle
                # cleanly if the client is gone — the next cycle re-reads it, or the
                # loop exits on _started=False.
                _client = self._cariad_client
                if _client is None:
                    continue
                results = await asyncio.gather(
                    *[_client.get_status(vin) for vin in vins],
                    return_exceptions=True,
                )
                fresh: dict[str, Any] = {}
                any_success = False
                # Lazy-initialise v1.8.7 tracking dicts so tests that bypass
                # __init__ (and pre-1.8.7 instances reloaded after upgrade)
                # still work.
                if not hasattr(self, "vehicle_failure_count"):
                    self.vehicle_failure_count = {}
                if not hasattr(self, "vehicle_last_good_at"):
                    self.vehicle_last_good_at = {}
                for vin, result in zip(vins, results):
                    if isinstance(result, Exception):
                        _LOGGER.debug("Poll failed for %s: %s", mask_vin(vin), type(result).__name__)
                        old = self._without_stale_held(vin, self.vehicles.get(vin, {}))
                        old["_poll_failed"] = True
                        self._redecide_stale(old)
                        fresh[vin] = old
                        self.vehicle_success[vin] = False
                        self.vehicle_failure_count[vin] = (
                            self.vehicle_failure_count.get(vin, 0) + 1
                        )
                        # v1.9.0 — Error Reporter capture. Per-VIN poll failure
                        # gets logged in the ring buffer with masked context so
                        # users can 1-click report it. Wrapped in try/except —
                        # error reporting must NEVER raise.
                        # A self-healing error is not reported (#814, #2649); see
                        # _is_selfhealing_poll_error.
                        if not _is_selfhealing_poll_error(result):
                            try:
                                record_error(
                                    self.error_buffer,
                                    exception=result,
                                    brand=self.entry.data.get(CONF_BRAND, ""),
                                    vin=vin,
                                    model=self.vehicles.get(vin, {}).get("model"),
                                    model_year=self.vehicles.get(vin, {}).get("model_year"),
                                    firmware=self.vehicles.get(vin, {}).get("firmware_version"),
                                    endpoint="get_status",
                                )
                            except Exception:  # noqa: BLE001
                                pass
                    elif isinstance(result, VehicleData):
                        # v2.15.0a10 (#481-residue) — a no-data poll (e.g. EU
                        # Data Act portal timeout/outage) returns a bare
                        # VehicleData carrying only the VIN. If we already hold
                        # good data for this car, keep it VISIBLE ("old but
                        # visible") and count this as a failed poll so the
                        # stale-cache watchdog engages — instead of overwriting
                        # SoC/odometer with blanks and resetting the failure
                        # counter + last-good timestamp. A VIN we've never seen
                        # falls through so a brand-new car still appears.
                        if getattr(result, "no_data", False) and self.vehicles.get(vin):
                            old = self._without_stale_held(vin, self.vehicles.get(vin, {}))
                            old["_poll_failed"] = True
                            self._redecide_stale(old)
                            fresh[vin] = old
                            self.vehicle_success[vin] = False
                            self.vehicle_failure_count[vin] = (
                                self.vehicle_failure_count.get(vin, 0) + 1
                            )
                            continue
                        else:
                            # v2.15.0b1 (C1) — multi-channel merge: union any
                            # armed supplementary read-only channel (e.g. vw.de
                            # authproxy) onto the primary snapshot before
                            # storing. No-op for single-channel entries →
                            # returns result unchanged.
                            result = await self._merge_supplementary(vin, result)
                        # v1.10.1 (#58 Phase 2) — wrap to_dict + _enrich
                        # in their own try/except. A single VehicleData
                        # field with an unexpected type used to crash
                        # the whole vehicle's poll mid-update; now the
                        # vehicle stays available with its previous data
                        # and the failure goes to the Error Reporter.
                        try:
                            data = result.to_dict()
                            data["_client"] = self._cariad_client
                            data["_poll_failed"] = False
                            enriched = await self._enrich(data)
                        except Exception as parse_err:  # noqa: BLE001
                            _LOGGER.warning(
                                "MyCupra Connect: post-parse failure for %s — "
                                "keeping previous data: %s",
                                mask_vin(vin), type(parse_err).__name__,
                            )
                            old = self._without_stale_held(vin, self.vehicles.get(vin, {}))
                            old["_poll_failed"] = True
                            self._redecide_stale(old)
                            fresh[vin] = old
                            self.vehicle_success[vin] = False
                            self.vehicle_failure_count[vin] = (
                                self.vehicle_failure_count.get(vin, 0) + 1
                            )
                            try:
                                record_error(
                                    self.error_buffer,
                                    exception=parse_err,
                                    brand=self.entry.data.get(CONF_BRAND, ""),
                                    vin=vin,
                                    model=self.vehicles.get(vin, {}).get("model"),
                                    model_year=self.vehicles.get(vin, {}).get("model_year"),
                                    firmware=self.vehicles.get(vin, {}).get("firmware_version"),
                                    endpoint="parse",
                                )
                            except Exception:  # noqa: BLE001
                                pass
                            continue
                        # b13 — Portal-safety: reconcile the fresh poll over
                        # the last-known-good snapshot — carry cumulative
                        # telemetry (SoC/odometer/range/…) forward when this
                        # poll omitted it, and reject a backwards odometer —
                        # so a partial portal payload never blanks a field and
                        # a glitched "km" reading never jumps down.
                        from .cariad.vehicle_cache import reconcile  # noqa: PLC0415
                        enriched, _discrepancies = reconcile(
                            self.vehicles.get(vin), enriched
                        )
                        if _discrepancies:
                            _LOGGER.debug(
                                "MyCupra Connect portal-safety %s: %s",
                                mask_vin(vin), "; ".join(_discrepancies),
                            )
                        # Per-source connectivity map for the connectivity
                        # binary_sensors (which sources this car is connected to,
                        # active vs standby, how many readings each provides). Fail-
                        # soft — a compute hiccup must never sink the poll.
                        try:
                            enriched["channel_status"] = self._compute_channel_status(
                                vin, enriched
                            )
                        except Exception as exc:  # noqa: BLE001
                            _LOGGER.debug(
                                "channel-status compute skipped (%s)",
                                type(exc).__name__,
                            )
                        fresh[vin] = self._apply_optimistic_hold(vin, enriched)
                        any_success = True
                        self.vehicle_success[vin] = True
                        self.vehicle_failure_count[vin] = 0
                        self.vehicle_last_good_at[vin] = datetime.now(tz=timezone.utc)
                    else:
                        fresh[vin] = self._redecide_stale(
                            self._without_stale_held(vin, self.vehicles.get(vin, {}))
                        )
                        self.vehicle_success[vin] = False
                        self.vehicle_failure_count[vin] = (
                            self.vehicle_failure_count.get(vin, 0) + 1
                        )
                with self._vehicles_lock:
                    self.vehicles.update(fresh)
                # b13 — Portal-safety: persist the merged snapshot (debounced)
                # so the recorded values survive a HA restart. Best-effort.
                try:
                    self._save_vehicle_cache()
                except Exception:  # noqa: BLE001
                    pass
                # #1340 — one-time registry cleanup: now that the first poll has
                # settled channel_status (all channels armed, incl. the in-poll
                # Škoda-official arm), prune connectivity sensors for channels this
                # account no longer arms (cyrano330's orphaned connectivity_eu_data_
                # act). Runs once per session; fail-soft, never blocks the poll.
                if not getattr(self, "_connectivity_reconciled", False):
                    self._connectivity_reconciled = True
                    self._reconcile_connectivity_entities()
                # Opt-in (default OFF): auto-provision monthly utility_meter helpers
                # for this account's cars. Runs once per session AFTER the first
                # poll (so the TOTAL_INCREASING source sensors exist in the
                # registry), only when the user enabled it, and as a background task
                # so it never blocks the poll (the helper is fully guarded).
                if not getattr(self, "_utility_meters_ensured", False):
                    self._utility_meters_ensured = True
                    from .const import CONF_AUTO_UTILITY_METERS  # noqa: PLC0415
                    if self.entry.data.get(CONF_AUTO_UTILITY_METERS):
                        from .utility_meter import (  # noqa: PLC0415
                            async_ensure_utility_meters,
                        )
                        self.hass.async_create_background_task(
                            async_ensure_utility_meters(
                                self.hass, self.entry, list(self.vehicles.keys())
                            ),
                            f"{DOMAIN}_utility_meters",
                        )
                # v2.26.0 (ckomma #21) — persist the companion rate-limit backoff
                # if it moved this poll. No-op for non-companion entries.
                self._persist_companion_rate_limit()
                # v1.9.0 — Refresh the two reporter repair issues. Cheap to
                # call: ``ensure_*_issue`` deletes when empty and updates
                # in-place when the IDs already exist.
                self._refresh_reporter_issues()
                await self._async_push_update(fresh, success=any_success)
                # Spritmonitor.de charging log: off unless the user chose a
                # Spritmonitor vehicle for a car in the options. Never lets a
                # failure reach the poll.
                try:
                    await self._async_spritmonitor_after_poll()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Spritmonitor step failed: %s", type(err).__name__)
            except Exception as err:  # noqa: BLE001
                is_transient_upstream = _is_selfhealing_poll_error(err)
                if is_transient_upstream:
                    # class only — the message can carry the phone's address.
                    _LOGGER.warning(
                        "MyCupra Connect: phone temporarily unavailable — %s",
                        type(err).__name__,
                    )
                else:
                    # class + status only — raw err str() can carry a VIN-path URL.
                    _LOGGER.error(
                        "MyCupra Connect poll error: %s (status=%s)",
                        type(err).__name__, getattr(err, "status", None),
                    )
                    # v1.9.0 — Error Reporter: outer poll-loop crash gets a
                    # buffer entry too. Critical because these are the kind of
                    # errors users hit and never know about (silent except).
                    try:
                        record_error(
                            self.error_buffer,
                            exception=err,
                            brand=self.entry.data.get(CONF_BRAND, ""),
                            endpoint="poll_loop",
                        )
                        self._refresh_reporter_issues()
                    except Exception:  # noqa: BLE001
                        pass
                if not hasattr(self, "vehicle_success"):
                    self.vehicle_success = {}
                if not hasattr(self, "vehicle_failure_count"):
                    self.vehicle_failure_count = {}
                # Mark all known VINs as failed — avoids stale-as-fresh.
                # ``is_vehicle_available`` still tolerates this for up to
                # ``_FAILURE_TOLERANCE`` consecutive failures and within
                # ``_STALE_CACHE_WINDOW`` so single-poll backend hiccups
                # don't ripple through every entity (we_connect_id #215).
                for vin in list(self.vehicles.keys()):
                    self.vehicle_success[vin] = False
                    self.vehicle_failure_count[vin] = (
                        self.vehicle_failure_count.get(vin, 0) + 1
                    )
                await self._async_push_update({}, success=False)

    async def async_shutdown(self) -> None:
        """Stop polling loop and release resources."""
        self._started = False
        self._shutting_down = True
        # Held push source first: stop listening and write the snapshot that
        # is still waiting for its delayed save, so a reload does not lose the
        # last event and does not leave a second listener behind. First, so a
        # failure further down cannot skip it. Never raises.
        await self._async_stop_drivepulse_hold()
        # v3.0.0a1 — the companion (ADB) client holds a TCP/ADB socket and a
        # worker thread that must be released on unload/reload, or a reconfigure
        # orphans the connection and (since ADB allows one authed session) can
        # block the freshly-built client from reconnecting until the phone times
        # out. Network clients have no ``close`` and are skipped.
        close = getattr(self._cariad_client, "close", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001
                pass
        # v4.4.0 (#968) — drop this entry's agent relay broker, so a reload does
        # not leave a stale one holding the token (two brokers on one token
        # resolve to neither, and the phone would stop binding).
        try:
            from .companion.relay import unregister_relay  # noqa: PLC0415

            unregister_relay(self.hass, self.entry.entry_id)
        except Exception:  # noqa: BLE001 - shutdown must not raise
            pass
        self._cariad_client = None
        _LOGGER.debug("MyCupra Connect: shutdown complete")

    # ── Vehicle Data Scout + Error Reporter (v1.9.0) ───────────────────────

    def _integration_version(self) -> str:
        """The manifest version for the two reports, or "" — never raises.

        #1736/#1738 — a Scout or error report is read by us days later, on a
        build we cannot see, so the report has to name it. The lookup (and the
        reason it must not be the awaitable one) lives in ``_version`` now that
        the Porsche login report needs the same line.
        """
        from ._version import integration_version  # noqa: PLC0415

        return integration_version(self.hass)

    def _refresh_reporter_issues(self) -> None:
        """Recreate / delete the two HA repair issues from current buffers.

        Called after every poll cycle. The pipeline functions handle the
        empty case (delete the issue) and the populated case (create or
        refresh in-place — registry de-dupes by issue_id).

        Wrapped here so a registry hiccup can't take down the poll loop.
        """
        brand = self.entry.data.get(CONF_BRAND, "")
        entry_id = getattr(self.entry, "entry_id", "") or ""
        version = self._integration_version()

        # Vehicle model name (e.g. "ID.4") makes the GitHub issue recognizable
        # at a glance and doubles as the maintainer's private per-model stat.
        # This goes into a PUBLIC issue title, so it must stay a *generic*
        # designation. The owner-set nickname is person-typed and is kept out of
        # the model slot upstream.
        # VIN stays masked. Entries are typically one car; pick the
        # first vehicle that carries a model name.
        model: str | None = None
        for vdata in getattr(self, "vehicles", {}).values():
            if isinstance(vdata, dict):
                m = vdata.get("model")
                if m:
                    model = m
                    break

        try:
            buffer = getattr(self, "error_buffer", None)
            records = list(buffer.records) if buffer is not None else []
            ensure_error_reporter_issue(
                self.hass,
                entry_id=entry_id,
                records=records,
                brand=brand,
                model=model,
                integration_version=version,
            )
        except Exception:  # noqa: BLE001
            pass

    def reporter_error_count(self) -> int:
        """Return the number of records in the error reporter ring buffer."""
        buffer = getattr(self, "error_buffer", None)
        return len(buffer) if buffer is not None else 0

    @property
    def is_active(self) -> bool:
        """Return True if the CARIAD polling loop is active."""
        return self._started

    def is_vehicle_available(self, vin: str) -> bool:
        """Return True if *vin* should be reported available to entities.

        Two-stage tolerance (v1.8.7):

        1. Up to ``_FAILURE_TOLERANCE`` consecutive failed polls do not
           flip the vehicle to unavailable. Single-poll backend hiccups
           are common on the CARIAD BFF and would otherwise break
           automations watching binary sensors (we_connect_id #215).
        2. Even past the tolerance threshold, if we still have a recent
           successful poll within ``_STALE_CACHE_WINDOW``, keep the
           vehicle visible. The cached state is shown with its
           ``last_updated_at`` so the user can tell it is stale; this
           matches the UX preference documented in myskoda #731.

        Defaults to True for unknown VINs (covers initial setup).
        """
        failures: dict[str, int] = getattr(self, "vehicle_failure_count", {}) or {}
        count = failures.get(vin, 0)
        if count < _FAILURE_TOLERANCE:
            return True
        last_good_map: dict[str, datetime] = (
            getattr(self, "vehicle_last_good_at", {}) or {}
        )
        last_good = last_good_map.get(vin)
        if last_good is not None:
            age = datetime.now(tz=timezone.utc) - last_good
            if age < _STALE_CACHE_WINDOW:
                return True
        # Truly unavailable — past tolerance and stale-cache window.
        return False

    def _lookup_own_device(
        self, registry: dr.DeviceRegistry, vin: str
    ) -> dr.DeviceEntry | None:
        """Look up our own vehicle device by VIN, entry-scoped.

        b13 — ``device_registry.async_get_device(identifiers=...)`` is deprecated
        (HA 2026.9, breaks 2027.8) because identifiers are no longer unique across
        config entries. ``async_get_device_by_identifier((domain, vin), entry_id)``
        (HA 2026.8+) scopes to THIS entry — strictly correct for our own device.
        getattr-guarded so pre-2026.8 cores fall back to the old method.
        """
        getter = getattr(registry, "async_get_device_by_identifier", None)
        if getter is not None:
            found: dr.DeviceEntry | None = getter((DOMAIN, vin), self.entry.entry_id)
            return found
        return registry.async_get_device(identifiers={(DOMAIN, vin)})

    def _car_label(self, vin: str, data: dict) -> str:
        """What to call this car when telling the user about it.

        **The name the user gave it wins.** Renaming a device in Home Assistant
        is an explicit statement about what the car is called, and a card that
        then calls it something else reintroduces exactly the "which car does
        this mean" problem it was meant to solve. @starwarsfan reported the
        card reading ``Audi (myAudi)`` on a car he had named himself (#1896),
        after a first fix that routed the card through the device-name helper
        without ever consulting the registry — so the rename was invisible to
        it.

        The fallback is the derived device name, and the VIN is passed in
        explicitly rather than taken from the snapshot. ``_device_name`` reads
        ``vehicle["vin"]`` for its last-six fallback, and on a snapshot that
        has gone thin that key can be missing — which is the second half of
        what he saw: with neither a model nor a VIN to work with, the helper
        returns the bare brand label. The VIN is known here; it is what raised
        the card.
        """
        from .entity_base import _device_name  # noqa: PLC0415

        try:
            registry = dr.async_get(self.hass)
            device = self._lookup_own_device(registry, vin)
        except Exception:  # noqa: BLE001
            # Naming a car must never be the reason a repair card fails to
            # appear. A registry that cannot be read costs the nicer name,
            # not the warning.
            device = None
        if device is not None:
            chosen = (device.name_by_user or "").strip()
            if chosen:
                return chosen
        return _device_name({**data, "vin": vin}, self.entry.data.get("brand", "vag"))

    def _stale_threshold_s(self) -> int:
        """How old a capture may get before the feed counts as frozen.

        The same figure ``_enrich`` uses, lifted out so the verdict can be
        re-decided without re-running the enrichment.

        #2209 - the floor is the option ``stale_threshold_hours`` (default 24 since #1917,
        1 to 168); eight scan intervals still apply on top of it. The Repair
        does not use this figure alone, see ``_enrich``.
        """
        raw = self.entry.options.get(CONF_STALE_THRESHOLD_HOURS)
        if raw is None:
            raw = self.entry.data.get(CONF_STALE_THRESHOLD_HOURS)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raw = DEFAULT_STALE_THRESHOLD_HOURS
        hours = min(
            max(int(raw), MIN_STALE_THRESHOLD_HOURS), MAX_STALE_THRESHOLD_HOURS
        )
        interval_s = max(
            int(
                self.entry.options.get(CONF_SCAN_INTERVAL)
                or self.entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            )
            * 60,
            _CC_MIN_INTERVAL_S,
        )
        return max(hours * 3600, 8 * interval_s)

    def _redecide_stale(self, vehicle: dict[str, Any]) -> dict[str, Any]:
        """Re-decide ``data_stale`` on a snapshot that is being republished.

        The verdict is computed in exactly one place — ``_enrich`` — and
        ``_enrich`` only runs on a poll that parsed vehicle data. Every path
        that republishes the previous snapshot instead used to carry the old
        verdict with it, and ``strip_runtime`` keeps every key without a
        leading underscore, so it was written to disk and read back on load
        too. The result was the failure this guards against (#1920): a *not
        stale* verdict decided while the data was still fresh, saved,
        restored, and held through every empty read afterwards — so the one
        indicator whose job is to report a frozen feed could read "no"
        indefinitely. @Mex-ai11's entry served a nine-day-old snapshot while
        reporting itself fine (#1851).

        Deciding it needs no fresh poll. The capture stamp is carried forward
        and the age is measured against it, so a republished snapshot gets a
        verdict that is true *now* rather than true when it was last read.

        There is no "values moved" exemption here, deliberately. That
        exemption (#1688) exists because a stamp can read old while readings
        change underneath it — but on a republish nothing has changed by
        definition, so applying it would be a way of answering "is this
        stale" with "it was not, last time".
        """
        age = _capture_age_s(vehicle)
        vehicle["data_stale"] = None if age is None else age >= self._stale_threshold_s()
        return vehicle

    def _active_vins(self, vins: list[str]) -> list[str]:
        """Drop VINs whose HA device *the user* disabled, so a deactivated
        vehicle stops being polled and stops consuming the daily request budget.

        Reported by Marco Schmidt via the Home Assistant Tipps und Tricks
        Facebook group: he disabled his second car but it kept updating, because
        disabling a device removes its entities without stopping the coordinator
        from polling the VIN. A vehicle with no device yet (first run) is always
        polled; polling resumes automatically when the device is re-enabled.

        Only a *user*-disabled device is skipped (``DeviceEntryDisabler.USER``).
        A device HA disabled for its OWN reasons (``CONFIG_ENTRY`` / ``INTEGRATION``
        — e.g. a transient registry state during a reload) must keep polling, or
        a car could silently fall out of rotation without the owner ever touching
        it and never come back short of clearing the state by hand (#1234 — one
        VIN on a multi-car account going quiet while its sibling kept updating).
        """
        try:
            registry = dr.async_get(self.hass)
        except Exception:  # noqa: BLE001
            return vins
        active = [
            vin
            for vin in vins
            if (dev := self._lookup_own_device(registry, vin)) is None
            or dev.disabled_by != dr.DeviceEntryDisabler.USER
        ]
        if len(active) != len(vins):
            _LOGGER.debug(
                "Skipping %d disabled vehicle(s) this poll", len(vins) - len(active)
            )
        return active

    def _seed_last_good_from_snapshot(
        self, saved_at_raw: Any, vins: list[str]
    ) -> None:
        """Seed ``vehicle_last_good_at`` for restored VINs from the snapshot's
        own save time. Without it a restored vehicle carries no last-known-good
        timestamp, so the first failed poll after a restart drops every entity
        to unavailable even though a valid cached snapshot is loaded
        (``entity_base`` availability requires ``last_good``). ``setdefault`` so
        a live value already present this session is never overwritten; a
        missing or malformed ``saved_at`` is a no-op."""
        if not hasattr(self, "vehicle_last_good_at") or self.vehicle_last_good_at is None:
            self.vehicle_last_good_at = {}
        if not isinstance(saved_at_raw, str):
            return
        try:
            dt = datetime.fromisoformat(saved_at_raw)
        except ValueError:
            return
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        for vin in vins:
            self.vehicle_last_good_at.setdefault(vin, dt)

    # ── Capabilities & feature-state plumbing (Session 2A foundation) ──────

    def command_method_available(self, command_id: str) -> bool:
        """v3.0.0a1 — does the active client implement this command?

        Separate from ``command_capability_supported`` on purpose: that answers
        a BACKEND capability question, this answers a CLIENT-method question.
        The dispatcher calls ``getattr(self._cariad_client, command_id)``, so a
        command whose method is absent could only ever raise AttributeError on
        press (the "Unexpected exception" traceback class). Command-entity spawn
        sites gate on this in addition to the capability check, mirroring the
        long-standing guard in ``switch.py``. Matters for the companion (ADB)
        client, which implements only climate + charge, and (#2122) for the
        network clients built on ``CariadBaseClient``: there ``supports_command``
        counts a command the client only inherits as the base-class placeholder
        (``raise NotImplementedError``) as missing.
        A missing/None client returns True so setup-time entity creation before
        the client is built is unaffected (capability check still applies).
        """
        client = getattr(self, "_cariad_client", None)
        if client is None:
            return True
        supports = getattr(client, "supports_command", None)
        if callable(supports):
            return bool(supports(command_id))
        return hasattr(client, command_id)

    def async_set_updated_data(self, data: Any) -> None:
        """Fold every enum value onto its options before HA sees the data.

        **#2030 (@Kaputnixx) — the third path.** #1739 put the fold in two
        places, the enrichment step and the cache restore, and its test asserts
        the call is present in both. The docstring of that test claims "EVERY
        path that reaches the platforms", and the claim was wrong: it checks the
        two paths it knows rather than enumerating the paths that exist. There
        are **six** ``async_set_updated_data`` call sites in this module, and
        four of them push ``dict(self.vehicles)`` without enriching.

        One of those four runs on a timer. ``_poll_loop`` calls
        ``_advance_historical_exports`` on every iteration; that imports a
        pending EU-Data-Act export, writes the parsed snapshot straight into
        ``self.vehicles[vin]`` (or gap-fills the current one from it) and pushes.
        The export dialect carries ``plug_state`` and publishes the verbose
        upper-case token, so a Škoda on 5.2.3 got ``'DISCONNECTED'`` handed to a
        sensor whose options are lower-case — 112 ValueErrors in 22 hours at the
        reporter's 12-minute scan interval, the Charging Port entity dead, and a
        reload fixing it only until the next poll. He deduced the existence of
        this path from the symptom before anyone read the code.

        So the fold moves to the one place every path must pass instead of being
        repeated at each producer. That is the difference between a guard that
        covers the sites someone remembered and a guard that cannot be bypassed:
        a seventh call site added next year inherits it for free.

        ``normalize_enum_states`` mutates in place, and the pushes pass a
        *shallow* copy of ``self.vehicles``, so the stored snapshot is cleaned
        too rather than only the copy on its way out — which is what stops the
        raw token from being written back to disk and restored later. Folding an
        already-folded value is a no-op, so the paths that normalise earlier are
        unaffected.
        """
        if isinstance(data, dict):
            for vehicle in data.values():
                if isinstance(vehicle, dict):
                    normalize_enum_states(vehicle)
        super().async_set_updated_data(data)

    async def _async_push_update(self, data: dict, success: bool = True) -> None:
        """Push vehicle data to HA.

        Implements log_when_unavailable: logs once when going offline,
        once when coming back online — never fills logs with repeated errors.
        Also removes stale devices when vehicles disappear from the account.
        """
        if getattr(self, "_shutting_down", False):
            # A poll the unload let finish: HA removes this entry's listeners
            # only after the unload, so a push here would spawn entities on the
            # cleared platform, tied to this dead coordinator (stuck values, and
            # the reloaded entry's twins rejected as duplicate unique ids). The
            # read is already in the vehicle cache the reloaded entry restores.
            return
        if success:
            if not self._was_available:
                _LOGGER.info("MyCupra Connect: vehicle reachable again")
                self._was_available = True

            # Remove devices for VINs no longer present in the account
            await self._async_remove_stale_devices(set(data.keys()))

            # b14 (experimental) — feed the state-transition detector ONLY here,
            # on a real data push. The 5 optimistic-echo async_set_updated_data(
            # dict(self.vehicles)) calls must NOT feed it (they'd fire phantom
            # transitions on a command echo). No-op unless a trigger subscribed.
            # getattr-guarded: the hook is purely additive, so a coordinator built
            # without __init__ (test __new__ path) simply skips it.
            _detector = getattr(self, "_transition_detector", None)
            if _detector is not None:
                _detector.feed(data)

            self.async_set_updated_data(data)
            _LOGGER.debug("MyCupra Connect: pushed %d vehicle(s) to HA", len(data))
        else:
            if self._was_available:
                _LOGGER.warning(
                    "MyCupra Connect: vehicle unreachable — entities set to unavailable"
                )
                self._was_available = False
            self.last_update_success = False
            self.async_update_listeners()

    def _prune_absent_vehicles(self, account_vins: set[str], brand: str) -> None:
        """#1628 — drop cached vehicles no longer on the account.

        ``account_vins`` MUST come from a genuine, non-empty account enumeration
        (never a partial/fallback list), so this never removes a real car. Pruning
        stops the deleted car from being polled (the poll loop drives off
        ``self.vehicles``); the pruned VIN then leaves the pushed data and
        :meth:`_async_remove_stale_devices` removes its stale device on the next
        push. Per-VIN sidecar state is dropped too so nothing dangles.
        """
        gone = [
            v for v in list(self.vehicles)
            if not str(v).startswith("_") and str(v) not in account_vins
        ]
        if not gone:
            return
        with self._vehicles_lock:
            for v in gone:
                self.vehicles.pop(v, None)
                self.vehicle_failure_count.pop(v, None)
                self.vehicle_last_good_at.pop(v, None)
                self._optimistic_hold.pop(v, None)
        _LOGGER.info(
            "MyCupra Connect: %d vehicle(s) no longer on the account pruned "
            "from the cache for %s", len(gone), brand,
        )

    async def _async_remove_stale_devices(self, current_vins: set) -> None:
        """Remove device registry entries for VINs no longer in the account.

        Implements the stale-devices Gold quality scale rule.
        Only removes devices that were previously seen (in coordinator.data)
        but are no longer returned by the API.

        v1.17.0 — when a vehicle disappears from the account (sold,
        ownership transferred, deactivated by manufacturer), raise a
        persistent_notification BEFORE removing the device so the user
        knows why their entities just vanished. Pattern adapted from
        ``upstream/homeassistant-pycupra`` v0.2.14 ("if a previously-
        configured vehicle is not found or is deactivated at startup,
        log a warning and raise a HA notification") — applied here on
        every poll, not just startup, so account changes mid-session
        also surface.
        """
        if not self.data:
            return  # First run — nothing to clean up

        device_reg = dr.async_get(self.hass)
        previous_vins = set(self.data.keys()) - {"_meta"}

        for stale_vin in previous_vins - current_vins:
            device_entry = self._lookup_own_device(device_reg, stale_vin)
            if device_entry is not None:
                _LOGGER.warning(
                    "MyCupra Connect: vehicle %s removed from account — "
                    "device + entities will be deleted",
                    mask_vin(stale_vin),
                )
                # v1.17.0 — surface a persistent notification BEFORE
                # the device gets removed so the user knows why their
                # entities just vanished. Best-effort: notification
                # must never block device removal.
                try:
                    from homeassistant.components import persistent_notification  # noqa: PLC0415
                    persistent_notification.async_create(
                        self.hass,
                        message=(
                            f"Das Fahrzeug **{mask_vin(stale_vin)}** ist "
                            f"nicht mehr in deinem VAG-Konto verfügbar. "
                            f"Mögliche Ursachen:\n\n"
                            f"- Verkauft / Eigentümerwechsel\n"
                            f"- Connect-Subscription ist abgelaufen\n"
                            f"- Vom Hersteller deaktiviert\n\n"
                            f"Alle Entities + Geräte für diese VIN werden "
                            f"jetzt entfernt. Long-term-Statistik-Historie "
                            f"bleibt erhalten und kann nach erneutem "
                            f"Hinzufügen weiterverwendet werden."
                        ),
                        title="MyCupra Connect — Fahrzeug entfernt",
                        notification_id=f"mycupra_connect_vehicle_removed_{stale_vin}",
                    )
                except Exception:  # noqa: BLE001
                    pass  # Notification is informational only
                device_reg.async_remove_device(device_entry.id)

    async def _enrich(self, data: dict) -> dict:
        """Universal post-processing after every get_status() call.

        Sets fields that every brand should have but individual clients may omit:
        - last_updated_at: always UTC now
        - vehicle_state: derived from is_driving / charging_state / connection
        - is_driving: if not set by client, derive from vehicle_state
        - parking_address / parking_city: reverse geocode if lat/lon available (best-effort)
        """

        # Always stamp when we fetched
        data["last_updated_at"] = datetime.now(tz=timezone.utc)

        # #1055 (@ChristophCaina) — normalize the plug-connection text state so the
        # enum sensor can localize it. Brands emit different casings (Škoda
        # CONNECTED, VW/SEAT connected) and VW/CARIAD occasionally sends an
        # 'invalid'/'unsupported' sentinel. Lowercase it and keep only the two
        # real values; anything else → None (unavailable) rather than an
        # untranslatable raw string. plug_connected (the boolean) is unaffected.
        # #1739 (@awood-ops) — this was a plug_state-only block guarded by
        # ``isinstance(_plug_state, str)``, i.e. a barrier that only inspected the
        # type it already trusted, on only one of the two paths that reach the
        # entities, for only one of the five enum sensors. All three of those were
        # wrong in the same way. ``normalize_enum_states`` folds every enum
        # sensor's value onto its own declared options and is called from the cache
        # restore as well; see its docstring for why the restore path matters.
        normalize_enum_states(data)

        # #1739 (@awood-ops) — on EU Data Act portal entries the portal never
        # delivers the plug_state label, only the boolean plug_connected, so the
        # enum sensor could never hold a value while the cable was demonstrably
        # in (his charging_status read CHARGING_HV_BATTERY and the
        # charging_cable_connected binary sensor read on, from the same poll).
        #
        # Derived ONLY in the positive direction, and that asymmetry is the
        # point. plug_connected has three producers: the plug enum itself (in
        # which case plug_state is already set and this never runs), a
        # German-language negation heuristic on a different signal field, and an
        # inference from an active charging session. Charging proves the cable is
        # in; NOT charging proves nothing, and a missing or re-worded text makes
        # the heuristic False just as readily as a real disconnection does. A
        # "disconnected" out of such a False would be #1403 all over again, and
        # that comment still stands: a definite wrong answer is worse than an
        # absent one. So a False leaves the sensor without a value, which HA
        # renders as unknown — the honest state for "we cannot tell".
        #
        # ``is True`` rather than a truthiness test: the boolean is the contract,
        # and a stray "0"/"no" string must not read as connected.
        if data.get("plug_state") is None and data.get("plug_connected") is True:
            data["plug_state"] = "connected"
            # Provenance, so triage never mistakes the derived label for a
            # portal reading. field_sources is the established map (see
            # _PROVENANCE_MAPS); the "derived:" prefix is new and deliberate.
            _fs = data.get("field_sources")
            if isinstance(_fs, dict):
                _fs["plug_state"] = "derived:plug_connected"

        # Fuel-level % from a user-configured tank capacity + the litres reading.
        # acpp plug&play reports litres, not a %, and the tank size isn't in the
        # feed — so the user supplies it in Options (0 = off, litres only). Only
        # fills fuel_level when the source gave none; never overwrites a real %.
        _tank_cap = self.entry.data.get(CONF_FUEL_TANK_CAPACITY, 0)
        _fuel_l = data.get("fuel_level_liters")
        if (isinstance(_tank_cap, (int, float)) and not isinstance(_tank_cap, bool)
                and _tank_cap > 0 and isinstance(_fuel_l, (int, float))
                and not isinstance(_fuel_l, bool) and _fuel_l >= 0):
            data["fuel_tank_capacity_liters"] = int(round(_tank_cap))
            # A percentage on loan from a held push source is not "a real %"
            # of this car's own channel: the litres are this poll's reading,
            # the held value can be days old. The derived value replaces it,
            # and the held source's entries for the field go with it.
            _fuel_owners = data.get("field_sources")
            _fuel_is_held = (
                isinstance(_fuel_owners, dict)
                and is_held_source(_fuel_owners.get("fuel_level"))
            )
            if data.get("fuel_level") is None or _fuel_is_held:
                data["fuel_level"] = max(
                    0, min(100, int(round(_fuel_l / _tank_cap * 100))))
                if _fuel_is_held:
                    _release_held(data, ["fuel_level"])

        # Battery State of Health. Audi device-grant cars now carry a REAL SoH read
        # from the batteryHealthState BFF job (set upstream in the API layer), so we
        # only ever derive one here as a FALLBACK when the backend gave none — never
        # overwrite the measured value with the estimate. The derived path needs the
        # user's nameplate NET capacity (CONF_BATTERY_NOMINAL_KWH): VW passenger cars
        # ship no SoH field and the official app derives none, and one model name maps
        # to several battery options, so we never guess it. SoH% = current max
        # capacity / nominal. The plausibility band means a nominal only applies to the
        # car it actually fits, so on a multi-car account the others simply get no SoH
        # rather than a wrong one.
        if data.get("battery_soh_pct") is None:
            _soh = _battery_soh_pct(
                data.get("battery_cap_kwh"),
                self.entry.data.get(CONF_BATTERY_NOMINAL_KWH),
            )
            if _soh is not None:
                data["battery_soh_pct"] = _soh

        # v2.22.0 (evcc) — normalized IEC-61851 charge status for the evcc
        # connector (see docs/EVCC.md). Only set for cars that report charging
        # data (EVs); combustion cars leave it unset so no phantom sensor spawns.
        _evcc = evcc_charge_status(data)
        if _evcc is not None:
            data["evcc_charge_status"] = _evcc

        # v1.20.0 Bundle 2 Phase A — Skoda static-info enrichment.
        # If we have a cached vehicle-information + equipment block
        # for this VIN, surface the most-useful fields onto the data
        # dict for HA DeviceInfo + new sensors. Brand-restricted
        # (Skoda only currently). Lazy refresh: trigger a 24h-cache
        # check so the next poll picks up changes (model rename in
        # MyŠkoda app, software update, retrofit).
        vin = data.get("vin")
        if isinstance(vin, str) and vin:

            def _first_str(*cands: Any) -> str | None:
                for _c in cands:
                    if isinstance(_c, str) and _c.strip():
                        return _c.strip()
                return None

            _best_model = _first_str(
                data.get("media_long_name"),   # media long name (SEAT/CUPRA)
                data.get("media_short_name"),  # media short name
                data.get("model"),             # brand-specific model already set
            )
            if _best_model:
                data["model"] = _best_model

        # #465 (@TomJonesGreggs) — CAPTURE-age staleness (complementary to the
        # poll-failure watchdog): the poll keeps succeeding and last_updated_at
        # stays fresh, but the car's own data-capture time (last_seen_at) has
        # frozen — a lapsed EU-DA feed presenting days-old data as live. Flag it
        # per VIN once the capture age passes a generous floor (72 h, well past a
        # parked car's sleep heartbeat), auto-clear when a fresher capture lands.
        _vin_sd = data.get("vin")
        if isinstance(_vin_sd, str) and _vin_sd:
            from .stale_data_issue import (  # noqa: PLC0415
                STALE_DATA_MIN_AGE_S,
                clear_stale_data_issue,
                raise_issue_stale_data,
            )
            # #2209 - the verdict and the portal health state follow the option;
            # the Repair keeps its own 72 h floor, so a low option never raises
            # it earlier, while a high option holds it back with the verdict.
            _threshold_s = self._stale_threshold_s()
            _repair_threshold_s = max(STALE_DATA_MIN_AGE_S, _threshold_s)
            # #5 (#1431 Lagaff86) — the EU-DA portal ships a fresh data block
            # next to a frozen one, so THIS poll's raw last_seen_at can be the
            # OLDER contested stamp while a newer capture is already recorded.
            # _enrich runs before reconcile in every flow, so self.vehicles still
            # holds the previous (advance-only-held) snapshot: measure the age
            # against the FRESHEST of this poll and that recorded value, so a
            # stale stamp next to a fresh one does not fire a false "N hours old"
            # repair. A genuinely fresher capture (smaller age) still wins and
            # clears the repair; a genuinely frozen feed (both old) still flags.
            # #1917 -- the same comparison also says WHICH field set the winning
            # age and which channel it came from, read from the winning snapshot,
            # so the repair can name them. The age itself is unchanged.
            _prev_snap = (getattr(self, "vehicles", None) or {}).get(_vin_sd)
            _age, _age_field, _age_source = _freshest_capture_age(data, _prev_snap)
            # #465 — automatable twin of the stale-data Repair: a
            # device_class=PROBLEM binary the user can drive automations off,
            # from the SAME capture-age + threshold so the binary and the Repair
            # can never disagree. Brand-agnostic; None (→ entity hidden) for a read
            # that carries no capture timestamp.
            # #1688 (@Datendieb) — a capture timestamp the car itself freezes
            # must not outvote values we can SEE moving. On his Multivan the
            # portal kept delivering (odometer 18987 → 19002, SoC 79 → 45 → 82
            # across one afternoon) while car_captured_* stayed on 28 September,
            # so the age came out at 105 h and the Repair fired on data that was
            # minutes old. We report VW's stamp faithfully; the verdict built on
            # it was the part that was wrong.
            #
            # The rule is deliberately ONE-DIRECTIONAL: changed values PROVE
            # freshness, unchanged values prove nothing. A car parked for days
            # legitimately repeats its readings, and that case must keep relying
            # on the capture age — otherwise a genuinely frozen feed would stop
            # being reported, which is what this Repair exists for.
            _moved = _values_moved(_prev_snap, data)
            if _moved and _age is not None and _age >= _threshold_s:
                _LOGGER.debug(
                    "MyCupra Connect %s: capture stamp reads %dh old but %s "
                    "changed since the last poll — not treating as stale (#1688)",
                    mask_vin(_vin_sd), int(_age // 3600), _moved,
                )
            data["data_stale"] = (
                None if _age is None
                else (False if _moved else _age >= _threshold_s)
            )
            if _age is not None and _age >= _repair_threshold_s and not _moved:
                # #1896 — name the car the way the device page names it, from
                # the same helper, so the two cannot drift apart. A warning that
                # says only "***022149" is unactionable on a two-car account:
                # the reporter had an Audi and a Škoda and could not tell which
                # one it meant without looking the VIN up.
                raise_issue_stale_data(
                    self.hass, self.entry.entry_id, _vin_sd,
                    masked_vin=mask_vin(_vin_sd), age_hours=int(_age // 3600),
                    car=self._car_label(_vin_sd, data),
                    basis_field=_age_field, basis_source=_age_source,
                )
            else:
                clear_stale_data_issue(self.hass, self.entry.entry_id, _vin_sd)

        # Fix #32: Defensive is_charging reset.
        # When plug is disconnected, charging MUST be False regardless of API state.
        # Prevents is_charging staying stuck on "True" after charging ends.
        # On a companion entry only a KNOWN disconnect counts: the app screens
        # never show the plug, so it stays None there, and a None used to force
        # a live charging session to "not charging". Cloud channels keep the
        # original rule, so a poll without the plug block still clears a stuck
        # is_charging.
        _plug = data.get("plug_connected")
        _unplugged = _plug is False
        if _unplugged and data.get("is_charging"):
            data["is_charging"] = False
            _LOGGER.debug(
                "is_charging reset to False — plug not connected (defensive fix #32)"
            )

        # Derive vehicle_state if not set by client. is_online is TRI-STATE:
        # True (online), False (explicitly offline), or None (unknown — the vw.de
        # authproxy and EU-Data-Act channels never report it; to_dict/asdict keeps
        # the key present as None). #923: the old `not is_online` test read None as
        # falsy and stamped OFFLINE on every VW EU authproxy car even while it was
        # answering reads. Only an explicit False is OFFLINE now; when is_online is
        # unknown and there is no driving/charging signal, leave vehicle_state
        # unset rather than fabricate a state (Hard Rule #8).
        if not data.get("vehicle_state"):
            online = data.get("is_online")
            if online is False:
                data["vehicle_state"] = "OFFLINE"
            elif data.get("is_driving"):
                data["vehicle_state"] = "DRIVING"
            elif data.get("is_charging"):
                data["vehicle_state"] = "CHARGING"
            elif online is True:
                data["vehicle_state"] = "PARKED"
            elif (
                data.get("is_driving") is False
                and data.get("is_charging") is False
            ):
                # Discussion #1415 (@theblarney1) — a portal-fed car never gets
                # here otherwise, and the sensor sat permanently unknown.
                #
                # Reaching this branch already means ``online`` is None: False
                # is taken by the OFFLINE branch at the top and True by the
                # PARKED branch directly above. An explicit ``online is None``
                # here read well and was removed after the mutation check
                # could not make its absence fail — a condition no test can
                # pin is documentation pretending to be logic, so the
                # reasoning is written here instead.
                #
                # The EU Data Act portal sends ``is_online`` ZERO times
                # (measured: no writer for it anywhere in _eu_data_act.py), so
                # ``online`` is always None on such a car, and none of the four
                # branches above could fire. It does send the other two
                # affirmatively — ``is_driving`` True/False from the standstill
                # signal, ``is_charging`` from the charging state — so "not
                # driving and not charging" is a statement the feed actually
                # makes, not an absence being read as a negative.
                #
                # That distinction is why this is ``is False`` and not ``not
                # data.get(...)``. A falsy test would also match None and
                # stamp PARKED on a car that told us nothing, which is exactly
                # the fabrication Hard Rule #8 forbids. With identity checks
                # the last row of the truth table — nothing known at all —
                # still yields unknown.
                #
                # Worth being clear about the scope, because the public
                # diagnosis of this was narrower and wrong: it is not a
                # CUPRA/SEAT problem and not the 403 wall. ``vehicle_state`` is
                # derived here, channel-agnostically, for every brand, so the
                # sensor was unknown on EVERY portal-fed car of every brand.
                data["vehicle_state"] = "PARKED"
            elif data.get("parking_brake_engaged") is True:
                # #2076 (@EcksteinU, ID.3 on the EU Data Act portal) — the
                # maintainer's decision of 2026-12-01, which relaxes the #1415
                # "only clear evidence" rule for exactly this one signal: with
                # no other evidence (online unknown, no driving/charging
                # reading above), an engaged parking brake reads as PARKED.
                # Every branch above keeps priority, and a released or unknown
                # brake still leaves the state unknown. This is an inference
                # from the brake, not a state the car sent, so it is recorded
                # in field_sources. is_driving is left alone.
                data["vehicle_state"] = "PARKED"
                _fs_vs = data.get("field_sources")
                if isinstance(_fs_vs, dict):
                    _fs_vs["vehicle_state"] = "derived:parking_brake_engaged"
            # else: nothing affirmative either way → leave unset (unknown)

        # Derive is_driving from vehicle_state if client didn't set it
        if not data.get("is_driving") and data.get("vehicle_state") == "DRIVING":
            data["is_driving"] = True

        # Reverse geocode parking position — opt-in, privacy-aware (#60).
        # Default OFF: vehicle GPS is sensitive and would otherwise be sent
        # to a third-party service (OpenStreetMap Nominatim) on every poll.
        if self._reverse_geocoding_enabled():
            lat = data.get("latitude")
            lon = data.get("longitude")
            if lat and lon and not data.get("parking_address"):
                try:
                    result = await self._reverse_geocode(float(lat), float(lon))
                    if result:
                        data["parking_address"] = result.get("address")
                        data["parking_city"] = result.get("city")
                except Exception:  # noqa: BLE001
                    pass  # geocoding is optional — never fail an update because of it

        return data

    def _reverse_geocoding_enabled(self) -> bool:
        """Return True if the user explicitly opted into reverse geocoding."""
        # Use direct comparison to True so MagicMock entries in tests don't
        # accidentally evaluate as truthy and trigger an HTTP call.
        options = dict(getattr(self.entry, "options", None) or {})
        data = dict(getattr(self.entry, "data", None) or {})
        return (
            options.get(CONF_ENABLE_REVERSE_GEOCODING, False) is True
            or data.get(CONF_ENABLE_REVERSE_GEOCODING, False) is True
        )

    async def _reverse_geocode(
        self, lat: float, lon: float
    ) -> dict[str, str | None] | None:
        """Reverse geocode lat/lon via Nominatim using HA's shared aiohttp session.

        The coordinate is rounded to 3 decimals (~110m) BEFORE it is used, both
        as the cache key and in the request, so we neither re-query the same
        parking spot every poll nor hand a third party more precision than a
        parking locality needs.
        """
        from homeassistant.helpers.aiohttp_client import (  # noqa: PLC0415
            async_get_clientsession,
        )

        # Lazy initialisation so tests bypassing __init__ still work.
        if not hasattr(self, "_geocode_cache"):
            self._geocode_cache = {}

        # Round ONCE, then use the rounded pair for everything below. Until
        # 5.2.3b1 the rounding reached only the cache key and the request still
        # carried `lat`/`lon` verbatim, so the full-precision parking position
        # of the car went to a third party while this docstring, and PRIVACY.md,
        # promised ~110m (#60 asked for the opt-in precisely because vehicle GPS
        # is sensitive). Blunting the request is the whole point; the cache is a
        # side benefit of using the same value twice.
        q_lat, q_lon = round(lat, 3), round(lon, 3)
        cache_key = (q_lat, q_lon)
        if cache_key in self._geocode_cache:
            return self._geocode_cache[cache_key]

        from aiohttp import ClientTimeout  # noqa: PLC0415

        session = async_get_clientsession(self.hass)
        url = (
            "https://nominatim.openstreetmap.org/reverse"
            f"?lat={q_lat}&lon={q_lon}&format=json&addressdetails=1"
        )
        headers = {"User-Agent": "ha-mycupra-connect (+https://github.com/zomtec/ha-mycupra-connect)"}
        try:
            async with session.get(
                url, headers=headers, timeout=ClientTimeout(total=5)
            ) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
        except Exception:  # noqa: BLE001
            return None

        addr = payload.get("address", {}) if isinstance(payload, dict) else {}
        display = payload.get("display_name", "") if isinstance(payload, dict) else ""
        result = self._compose_parking_location(addr, display)
        self._geocode_cache[cache_key] = result
        return result

    @staticmethod
    def _compose_parking_location(
        addr: dict[str, Any], display: str = ""
    ) -> dict[str, str | None]:
        """Turn a Nominatim address block into ``{address, city}``.

        The parking locality prefers the ``suburb`` so it matches the brand app
        (#1219, @mhanline: the Audi app shows the suburb ``Summer Hill``, not the
        metro ``Sydney``), falling back through broader levels so locales without
        a suburb (e.g. large US metros) never regress to blank. House-number
        placement is locale-specific — en/AU/UK/US write ``12 Main St``, DACH
        writes ``Hauptstraße 12`` — so house-before-road is used only outside the
        German-order countries, leaving existing DE/AT/CH users unchanged.

        #2199 (@bzykcar, Poland): there Nominatim often returns a housing estate
        or a residential area as the suburb or neighbourhood, so the suburb-first
        rule hid the town and the address carried no town at all. For the
        countries in ``_TOWN_FIRST_COUNTRIES`` the locality is the town (city,
        town, village or municipality, the suburb only when none is given) and
        the address is ``<postcode> <town>, <street> <house>``. Every other
        country keeps the #1219 composition unchanged.
        """
        road = addr.get("road") or addr.get("pedestrian") or addr.get("path") or ""
        house = addr.get("house_number") or ""
        suburb = (
            addr.get("suburb")
            or addr.get("neighbourhood")
            or addr.get("borough")
            or addr.get("quarter")
            or addr.get("city_district")
            or ""
        )
        city = (
            addr.get("city")
            or addr.get("town")
            or addr.get("village")
            or addr.get("municipality")
            or ""
        )
        state = addr.get("state") or addr.get("province") or ""
        postcode = addr.get("postcode") or ""

        country_code = str(addr.get("country_code") or "").lower()
        town_first = country_code in _TOWN_FIRST_COUNTRIES
        locality = (city or suburb) if town_first else (suburb or city)
        road_house_order = country_code in _ROAD_HOUSE_COUNTRIES
        if house and road:
            street = f"{road} {house}" if road_house_order else f"{house} {road}"
        else:
            street = house or road

        if town_first:
            town_line = " ".join(p for p in (postcode, locality) if p)
            address = ", ".join(p for p in (town_line, street) if p)
        else:
            state_zip = " ".join(p for p in (state, postcode) if p)
            address = ", ".join(p for p in (street, suburb, state_zip) if p)
        if not address:
            address = locality or (display[:60] if display else "")

        return {"address": address or None, "city": locality or None}

    def _seed_companion_synced_at(self, vins: list[str]) -> None:
        """#968 — start the companion's car sync time from the snapshot.

        The time only moves forward within a run, so starting from the
        restored value keeps a restart or reload from putting it back.
        """
        restore = getattr(self._cariad_client, "restore_synced_at", None)
        if restore is None:
            return
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        for vin in vins:
            raw = self.vehicles.get(vin, {}).get("companion_app_synced_at")
            seen = raw if isinstance(raw, datetime) else (
                dt_util.parse_datetime(raw) if isinstance(raw, str) else None
            )
            if seen is not None:
                restore(seen)

    def _save_vehicle_cache(self) -> None:
        """Persist the last-known-good vehicle snapshot (debounced 30s).

        Portal-safety: strips runtime-only keys and writes the recorded values
        to ``.storage`` so they survive a Home Assistant restart. Scheduled via
        ``async_delay_save`` so it never blocks the poll.
        """
        store = getattr(self, "_vehicle_store", None)
        if store is None:
            return

        def _snapshot() -> dict[str, Any]:
            from .cariad.vehicle_cache import (  # noqa: PLC0415
                account_identity_hash,
                strip_runtime,
            )
            from .const import CONF_VIN  # noqa: PLC0415
            with self._vehicles_lock:
                vehicles = {
                    vin: strip_runtime(v)
                    for vin, v in self.vehicles.items()
                    if vin != "_meta" and isinstance(v, dict)
                }
            return {
                "saved_at": datetime.now(tz=timezone.utc).isoformat(),
                "vehicles": vehicles,
                # #1878 — fingerprint of the account this snapshot belongs to, so
                # a reauth onto a DIFFERENT account (same entry id) discards it
                # rather than resurrecting the old account's SoC / position.
                "identity_hash": account_identity_hash(
                    self.entry.data.get(CONF_VIN)
                ),
            }

        store.async_delay_save(_snapshot, 30)

    async def _async_update_data(self) -> dict[str, Any]:
        """Manual refresh — fetches fresh status for all known VINs."""
        if not self._started or self._cariad_client is None:
            with self._vehicles_lock:
                return dict(self.vehicles)
        # #584 (2026-07-22, Mattheisen87) — capture the client into a local up
        # front. A Reconfigure runs an unload that sets ``self._cariad_client =
        # None`` mid-flight; without the local, the ``await`` below yields, the
        # attribute is nulled, and the next ``self._cariad_client.get_status``
        # raises ``'NoneType' object has no attribute 'get_status'`` (reported
        # right after Reconfigure). The captured object stays valid (or fails
        # cleanly as a closed session, handled by the except → cached data).
        client = self._cariad_client
        try:
            # #1434 — this manual-refresh path (triggered by
            # async_request_refresh(), i.e. after every command against ANY
            # vehicle on the account) was completely unfiltered: sending a
            # command to one car re-polled every other car too, including
            # ones the user disabled in HA.
            vins = self._active_vins(list(self.vehicles.keys()))
            results = await asyncio.gather(
                *[client.get_status(vin) for vin in vins],
                return_exceptions=True,
            )
            # v2.18.0 (A1) — same shape as the setup fetch: merge + enrich
            # outside the lock, assign inside.
            #
            # This path runs on every async_request_refresh(), i.e. after every
            # command. It stored the raw primary, so locking the car made its
            # supplementary fields (vw.de odometer, portal SoC, …) blank out
            # until the next poll tick — data we already had, thrown away.
            refreshed: list[tuple[str, dict[str, Any]]] = []
            for vin, result in zip(vins, results):
                if isinstance(result, Exception):
                    _LOGGER.debug("Refresh failed for %s: %s", mask_vin(vin), type(result).__name__)
                    self._drop_stale_held_in_place(vin)
                    continue
                if isinstance(result, VehicleData):
                    # v2.29.x — portal-safety, mirroring the poll path
                    # (coordinator.py:2214/2298). This manual-refresh path runs
                    # after EVERY command (async_request_refresh), so a no-data
                    # result (empty/failed portal ZIP -> no_data=True, all
                    # telemetry None) landed here and clobbered good
                    # SoC/odometer/range with blanks — the residual third member
                    # of the #702 self.vehicles clobber family. Keep
                    # last-known-good VISIBLE when we already hold it; otherwise
                    # reconcile the fresh payload over last-good so a partial
                    # refresh never blanks a field (and a backwards odometer is
                    # rejected). A never-seen VIN still falls through.
                    if getattr(result, "no_data", False) and self.vehicles.get(vin):
                        self._drop_stale_held_in_place(vin)
                        continue
                    merged = await self._merge_supplementary(vin, result)
                    data = merged.to_dict()
                    data["_client"] = client
                    enriched = await self._enrich(data)
                    from .cariad.vehicle_cache import reconcile  # noqa: PLC0415
                    enriched, _disc = reconcile(self.vehicles.get(vin), enriched)
                    # v4.7.10 (#465, toglo) — recompute the per-source
                    # connectivity map the SAME fail-soft way the poll loop does
                    # (see ~4160). This command-refresh path had skipped it, so
                    # after every command the connectivity binary_sensors + the
                    # Datenquelle sensor snapped to the last poll's map (or blank
                    # for a never-polled VIN) and flipped back on the next tick.
                    try:
                        enriched["channel_status"] = self._compute_channel_status(
                            vin, enriched
                        )
                    except Exception as exc:  # noqa: BLE001
                        _LOGGER.debug(
                            "channel-status compute skipped (%s)",
                            type(exc).__name__,
                        )
                    refreshed.append((vin, enriched))

            with self._vehicles_lock:
                for vin, data in refreshed:
                    self.vehicles[vin] = self._apply_optimistic_hold(vin, data)
            # v2.26.0 (ckomma #21) — persist a companion rate-limit backoff if a
            # write during this manual refresh tripped it. No-op otherwise.
            self._persist_companion_rate_limit()
            _LOGGER.debug("MyCupra Connect: Manual refresh OK")
            return dict(self.vehicles)
        except Exception as err:  # noqa: BLE001
            # class + status only — raw err str() can carry a VIN-path URL.
            _LOGGER.error(
                "MyCupra Connect: Manual refresh failed: %s (status=%s)",
                type(err).__name__, getattr(err, "status", None),
            )
            with self._vehicles_lock:
                return dict(self.vehicles)

    async def async_companion_doors(
        self, vin: str, *, lock: bool, code: str | None = None,
        confirmed: Callable[[], None] | None = None,
    ) -> None:
        """Lock or unlock through the companion app with the typed ``code``.

        The S-PIN is typed into the app each time and is never read from the stored
        config (#968): the API path's stored S-PIN must not be typed into the UI unasked.
        The new state is shown once the app shows it, never before: a car shown as locked
        while it is open is worse than a slow answer. ``confirmed`` runs at that moment.
        """
        spin = code
        if not spin:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="spin_required",
            )

        def shown() -> None:
            if confirmed is not None:
                confirmed()
            self._optimistic_set(vin, {"doors_locked": lock})

        await self._cariad_cmd(
            vin, "command_lock" if lock else "command_unlock", spin=spin, confirmed=shown,
        )

    async def async_lock(self, vin: str) -> None:
        await self.async_companion_doors(vin, lock=True)

    async def async_unlock(self, vin: str) -> None:
        await self.async_companion_doors(vin, lock=False)

    async def async_unlock_trunk(self, vin: str) -> None:
        """Porsche-only "unlock tailgate" (``TRUNK_UNLOCK``). EXPERIMENTAL.

        Grounding: My Porsche 20.26.37 ships ``TRUNK_UNLOCK`` as a real user
        action (its own action sheet with a security disclaimer, and its own
        ``TrunkCommandStatus`` Idle/Loading/CommandSuccess state machine — so
        the app treats it as an access command in its own right, not as a
        variant of UNLOCK). The command class has the same shape as
        ``UnlockCommand`` and its payload model is ``EmptyPayload{spin}``,
        which is why the client runs the identical S-PIN challenge/response
        protocol. That protocol choice is the grounded assumption, NOT a live
        capture — nobody has fired this at a real car yet.

        Brand gate before anything else: only ``PorscheClient`` implements
        ``command_unlock_trunk``. Dispatching on another brand would surface as
        an ``AttributeError`` deep inside the command pipeline, which reads
        like an integration bug; a ``feature_not_supported`` ServiceValidationError
        says the honest thing instead. Capability gate next (``access``, see
        ``cariad/_capabilities.py``) so a car whose account explicitly lacks
        remote access does not get a doomed command sent to it — tri-state, so
        only an explicit ``False`` blocks.
        """
        brand = str(self.entry.data.get(CONF_BRAND, "")).lower()
        if brand != "porsche":
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="feature_not_supported",
                translation_placeholders={"feature": "unlock_trunk"},
            )
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="spin_required",
        )

    async def async_start_climatisation(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI: climate flips to active
        # immediately. Backend value will overwrite on next poll if it
        # disagrees (which is rare — start succeeds for entitled VINs).
        await self._cariad_cmd_optimistic(
            vin, "command_start_climate",
            optimistic={
                "climatisation_state": "VENTILATION",
                "climatisation_active": True,
            },
        )

    async def async_stop_climatisation(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI.
        await self._cariad_cmd_optimistic(
            vin, "command_stop_climate",
            optimistic={
                "climatisation_state": "OFF",
                "climatisation_active": False,
            },
        )

    async def async_start_climate_control(
        self,
        vin: str,
        *,
        temp_c: float | None = None,
        glass_heating: bool | None = None,
        seat_fl: bool | None = None,
        seat_fr: bool | None = None,
        seat_rl: bool | None = None,
        seat_rr: bool | None = None,
        climatisation_at_unlock: bool | None = None,
        climatisation_mode: str | None = None,
    ) -> None:
        """v2.10.0 - rich climate-start with per-seat + mode payload.

        Only applicable for Audi + VW EU (CARIAD BFF accepts the full
        payload). Other brands fall through to the basic
        ``async_start_climatisation`` method - the extra payload fields are
        silently dropped because the OLA / mysmob / PPA backends reject
        them. Coordinator-level optimistic state matches the basic start
        path so the climate sensors flip immediately.
        """
        if self._cariad_client is None:
            _LOGGER.error(
                "MyCupra Connect: no CARIAD client - cannot execute "
                "command_start_climate_control"
            )
            return
        brand = str(self.entry.data.get(CONF_BRAND, "")).lower()
        if brand in ("audi", "volkswagen"):
            # #912 — the rich-payload service must honour the same PPE gate as
            # the basic start; without it a PPE car (A6 e-tron) always got a
            # targetTemperature in the body and rejected the whole command.
            await self._cariad_cmd_optimistic(
                vin, "command_start_climate_control",
                optimistic={
                    "climatisation_state": "VENTILATION",
                    "climatisation_active": True,
                },
                temp_c=temp_c,
                glass_heating=glass_heating,
                seat_fl=seat_fl,
                seat_fr=seat_fr,
                seat_rl=seat_rl,
                seat_rr=seat_rr,
                climatisation_at_unlock=climatisation_at_unlock,
                climatisation_mode=climatisation_mode,
            )
        else:
            # Fall through to the basic climatisation start for other
            # brands. Extra payload fields are silently dropped because
            # the non-CARIAD backends reject them on the wire.
            await self.async_start_climatisation(vin)

    async def async_start_charging(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI. Backend usually
        # transitions through READY_FOR_CHARGING → CHARGING within
        # 5–15 s; we set the final value optimistically.
        await self._cariad_cmd_optimistic(
            vin, "command_start_charging",
            optimistic={"charging_state": "CHARGING", "is_charging": True},
        )

    async def async_stop_charging(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI.
        await self._cariad_cmd_optimistic(
            vin, "command_stop_charging",
            optimistic={"charging_state": "NOT_CHARGING", "is_charging": False},
        )

    async def async_flash_lights(
        self, vin: str, duration_s: int = 10, honk: bool = False
    ) -> None:
        # SEAT/CUPRA require the user position in the honk-and-flash payload
        # (HTTP 400 otherwise). Other brands accept and ignore it.
        #
        # ️ [Inference] We pass the **vehicle's** last-known position
        # (cached from the most recent status poll) into the OLA
        # ``userPosition`` field. This is verified to work on the OLA
        # endpoint and matches the pycupra/myskoda implementations.
        # It is NOT verified that the official My SEAT / My CUPRA mobile
        # apps populate this field the same way (they may use phone GPS
        # instead). See ``cariad/api/seat_cupra.py:command_flash`` for
        # the full caveat. Pragmatic fix that passes server validation
        # — semantic correctness against the official apps is unverified.
        vehicle = self.vehicles.get(vin, {})
        await self._cariad_cmd(
            vin,
            "command_flash",
            latitude=vehicle.get("latitude"),
            longitude=vehicle.get("longitude"),
            # #1009 — honoured where the brand's own signal enum grounds them
            # (Volkswagen/Audi carry both; Skoda carries the horn but no
            # duration); brands where the values are not grounded accept and
            # ignore them rather than guessing a wire value.
            duration_s=int(duration_s),
            honk=bool(honk),
        )

    async def async_set_target_soc(self, vin: str, target: int) -> None:
        await self._cariad_cmd(vin, "command_set_target_soc", target=target)

    async def async_set_profile_target_soc(
        self, vin: str, profile_id: int | str, target: int
    ) -> None:
        """v2.31.0 — Škoda per-location target SoC (#25).

        Sets the target SoC of ONE charging profile (e.g. the profile active at
        the car's current GPS, ``currentVehiclePositionProfile``), distinct from
        the global ``set_target_soc``. The client echoes the whole profile back.
        """
        await self._cariad_cmd(
            vin, "command_set_profile_target_soc",
            profile_id=profile_id, target=target,
        )

    async def async_set_seat_heating(
        self,
        vin: str,
        front_left: bool | None = None,
        front_right: bool | None = None,
        rear_left: bool | None = None,
        rear_right: bool | None = None,
    ) -> None:
        """v2.31.0 — Škoda per-seat heating. Only the seats given are changed."""
        await self._cariad_cmd(
            vin, "command_set_seat_heating",
            front_left=front_left, front_right=front_right,
            rear_left=rear_left, rear_right=rear_right,
        )

    async def async_set_battery_care(self, vin: str, enabled: bool) -> None:
        """v2.18.0 — toggle battery-care (preservation) mode.

        The read side has shipped since v2.10.0 (``refresh_battery_care``
        fills ``battery_care_enabled`` + ``battery_care_target_soc_pct``) and
        the brand client has had the command just as long — nothing was ever
        wired between them, so the state was visible but not settable.
        """
        await self._cariad_cmd_optimistic(
            vin, "command_set_battery_care",
            optimistic={"battery_care_enabled": enabled},
            enabled=enabled,
        )

    async def async_set_battery_care_target(self, vin: str, target_pct: int) -> None:
        """v2.18.0 — set the battery-care top-charge target in percent.

        Not clamped here: the backend enforces 50-100 and rejects anything
        else, and a silent clamp would hide that constraint from the user.
        """
        await self._cariad_cmd_optimistic(
            vin, "command_set_battery_care_target",
            optimistic={"battery_care_target_soc_pct": target_pct},
            target_pct=target_pct,
        )

    async def async_set_climatisation_temperature(self, vin: str, temp_c: float) -> None:
        # Companion (ADB): the app's sheet has no Save, Start applies the dial.
        # With the climate off the temperature is only stored for the next
        # Start, so it skips the command lock and the post-command refresh (a
        # refresh reads the phone). While it runs, the dial is moved now: a
        # command like any other, which costs one car request.
        store = getattr(self._cariad_client, "store_climate_target_temperature", None)
        if callable(store):
            store(temp_c)
            self.async_update_listeners()
            if not (self.data or {}).get(vin, {}).get("climatisation_active"):
                return
        await self._cariad_cmd(vin, "command_set_climate_temperature", temp_c=temp_c)

    async def async_update_charging_settings(
        self,
        vin: str,
        target_soc: int | None = None,
        max_charge_current: str | None = None,
        auto_unlock_charge: bool | None = None,
    ) -> None:
        """v2.10.0 Group B - SEAT/CUPRA settable charge plan.

        Dispatches to ``command_update_charging_settings`` on the brand
        client. Wired on SeatCupraClient against POST
        /v1/vehicles/{vin}/charging/actions/update-settings; other
        brands raise AttributeError which Phase 2's
        ``record_command_failure`` classifies as MISSING_CAPABILITY.
        """
        await self._cariad_cmd(
            vin,
            "command_update_charging_settings",
            target_soc=target_soc,
            max_charge_current=max_charge_current,
            auto_unlock_charge=auto_unlock_charge,
        )

    async def async_find_charging_stations(
        self,
        latitude: float,
        longitude: float,
        radius_m: int = 5000,
        max_results: int = 25,
    ) -> list[dict[str, Any]]:
        """v2.0.0 (Big-Bang) — POI lookup for nearby charging stations.

        Returns a list of station dicts (raw backend fields). Currently
        wired for CARIAD-BFF brands (VW EU + Audi); other brands raise
        ``AttributeError`` which Phase-2 bookkeeping classifies as
        ``MISSING_CAPABILITY`` so users get a clean error message in
        the service-call response.
        """
        raise AttributeError(
            "find_charging_stations not supported for this brand "
            "(CARIAD-BFF only — Audi + VW EU)"
        )

    async def async_ask_assistant(
        self,
        vin: str,
        prompt: str,
        *,
        timezone: str = "",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """v2.31.0 — ask the MyŠkoda AI assistant ("Laura"); returns its answer.

        Škoda-only (mysmob ``ai-assistant/ask``); other brands raise
        ``AttributeError`` → a clean service-response error. Read-only advisory
        (route planning + product Q&A), never a vehicle command.
        """
        raise AttributeError(
            "ask_assistant is Škoda-only (MyŠkoda AI assistant)"
        )

    async def async_set_departure_timer(
        self,
        vin: str,
        timer_id: int,
        enabled: bool | None,
        departure_time: str | None,
        recurring_on: list[str] | None = None,
        charging: bool | None = None,
        climatisation: bool | None = None,
        target_soc_pct: int | None = None,
        one_off_day: str | None = None,
    ) -> None:
        """Set a departure timer via CARIAD API.

        v2.0.0 (Big-Bang) — accepts optional ``recurring_on`` list of
        weekday strings (``MONDAY``, ``TUESDAY``, …) so users can wire
        weekly preheat schedules via the ``mycupra_connect.set_departure_timer``
        service. Forwarded as-is to the brand client; clients that don't
        support per-weekday schedules ignore the param.

        v4.7.11 (departure-timer-rich-setter, myskoda #631/#640) — also
        forwards optional ``charging`` / ``climatisation`` / ``target_soc_pct``
        / ``one_off_day``. Only the CARIAD (vw.de/BFF) client sends them, and
        only for opted-in test-cohort entries (the BFF write field names are
        inferred from the read DTO); the other brand clients accept and ignore
        them so the cross-brand signature stays uniform. The companion (ADB)
        client refuses the charging, climatisation and target SoC fields and
        honours ``one_off_day``. ``enabled`` is None only on the companion,
        to leave the switch alone.
        """
        await self._cariad_cmd(
            vin,
            "command_set_departure_timer",
            timer_id=timer_id,
            enabled=enabled,
            departure_time=departure_time,
            recurring_on=recurring_on,
            charging=charging,
            climatisation=climatisation,
            target_soc_pct=target_soc_pct,
            one_off_day=one_off_day,
        )

    def _require_engine_capability(
        self, vin: str, feature: str, command_id: str
    ) -> None:
        """#2394 — brand + tri-state capability gate for remote engine commands.

        Only ``AudiClient`` implements the engine commands, and a car that does
        not advertise ``engineControl``/``engineRemoteStart`` answers the CARIAD
        BFF ``/engine/{VIN}/start`` with a 400/502 that reads like an integration
        bug (a petrol A6/S6 with no remote-start capability).
        Decide it up front instead: an honest ``feature_not_supported`` for the
        wrong brand or an explicit capability ``False``. Tri-state, same as every
        other command gate (cf. ``async_unlock_trunk``) — only an explicit
        ``False`` blocks; ``None`` (empty capability cache) passes.
        """
        if str(self.entry.data.get(CONF_BRAND, "")).lower() != "audi":
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="feature_not_supported",
                translation_placeholders={"feature": feature},
            )

    async def async_engine_start(self, vin: str) -> None:
        """v1.14.0 (#28) — Audi ICE Remote Engine Start.

        Audi-only — the underlying client method is implemented on
        ``AudiClient`` (CARIAD-BFF ``/vehicle/v1/engine/{VIN}/...``). The brand
        and capability gate (#2394) runs first so an unsupported car gets an
        honest ``feature_not_supported`` instead of a BFF 400/502 that reads
        like an integration bug.
        """
        self._require_engine_capability(vin, "engine_start", "command_engine_start")
        await self._cariad_cmd(vin, "command_engine_start")

    async def async_engine_stop(self, vin: str) -> None:
        """v1.14.0 (#28) — Audi ICE Remote Engine Stop. No S-PIN required.

        Same brand + capability gate as ``async_engine_start`` (#2394)."""
        self._require_engine_capability(vin, "engine_stop", "command_engine_stop")
        await self._cariad_cmd(vin, "command_engine_stop")

    # ── v1.17.1 (Bruno-Collection) — SEAT/CUPRA new commands ───────────

    async def async_start_ventilation(self, vin: str) -> None:
        """v1.17.1 — SEAT/CUPRA cabin ventilation (without aux-heating)."""
        await self._cariad_cmd(vin, "command_start_ventilation")

    async def async_stop_ventilation(self, vin: str) -> None:
        await self._cariad_cmd(vin, "command_stop_ventilation")

    async def async_start_active_ventilation(self, vin: str) -> None:
        """Škoda cabin active ventilation (airing without heating). Optimistic:
        the Škoda read never parses active_ventilation_state, so we set the
        running token here and _cariad_cmd_optimistic reverts it on a failed
        POST."""
        await self._cariad_cmd_optimistic(
            vin, "command_start_active_ventilation",
            optimistic={"active_ventilation_state": "ventilation"},
        )

    async def async_stop_active_ventilation(self, vin: str) -> None:
        await self._cariad_cmd_optimistic(
            vin, "command_stop_active_ventilation",
            optimistic={"active_ventilation_state": "off"},
        )

    async def async_start_camping(self, vin: str) -> None:
        """v2.31.0 — Škoda camping mode (climate comfort while parked)."""
        await self._cariad_cmd_optimistic(
            vin, "command_start_camping", optimistic={"camping_mode": True},
        )

    async def async_stop_camping(self, vin: str) -> None:
        await self._cariad_cmd_optimistic(
            vin, "command_stop_camping", optimistic={"camping_mode": False},
        )

    async def async_set_auto_unlock_plug(self, vin: str, enabled: bool) -> None:
        """v2.31.0 — Škoda: auto-unlock the charging plug once fully charged.

        The read side (``auto_unlock_when_charged``) has shipped a while; the
        client command maps the boolean to the mysmob ``PERMANENT``/``OFF`` enum.
        """
        await self._cariad_cmd_optimistic(
            vin, "command_set_auto_unlock_plug",
            optimistic={"auto_unlock_when_charged": enabled},
            mode="PERMANENT" if enabled else "OFF",
        )

    async def async_start_aux_heating(
        self,
        vin: str,
        duration_min: int | None = None,
        target_c: float | None = None,
    ) -> None:
        """Start engine pre-heater (Standheizung).

        v1.17.1: SEAT/CUPRA Webasto auxiliary heating start. Pre-flight
        S-PIN check (analog to ``async_unlock``) so HA shows a clean
        translation key rather than a low-level SpinError trace.

        v2.8.0: extended for Audi + VW EU. CARIAD-BFF accepts
        ``duration_in_min`` + ``target_temperature_in_kelvin`` in the
        body, no S-PIN required on this surface. SEAT/CUPRA's OLA
        endpoint silently drops these kwargs (see
        ``seat_cupra.command_start_aux_heating``).

        When the caller does not pass ``duration_min`` / ``target_c``
        the integration reads the per-config ``auxheat_duration`` /
        ``auxheat_target_temp`` numbers written by the v2.8.0
        ``VagConnectNumber`` sliders (options, folded into ``entry.data``
        by the update-listener — read options-then-data). If those are
        absent we fall back to the spec defaults (30 min, 21 C), matching
        the numbers the Audi + VW phone apps preselect.
        """
        brand = str(self.entry.data.get(CONF_BRAND, "")).lower()
        cariad_brand = brand in {"volkswagen", "audi"}

        # SEAT/CUPRA needs S-PIN, Audi + VW EU don't. Only enforce on
        # the SEAT/CUPRA path so VW/Audi users without S-PIN configured
        # can still use the engine pre-heater.
        if not cariad_brand:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="spin_required",
            )

        # b7 (grounded audit P1-3) — read options THEN data. The options
        # update-listener folds options into entry.data and blanks entry.options
        # (__init__.py), so by read time the slider values live in entry.data;
        # reading options alone always fell through to the 30 min / 21 C spec
        # defaults right after the user moved the slider. Mirrors _spin_from_entry
        # (below) and number.native_value.
        options = dict(getattr(self.entry, "options", None) or {})
        data = dict(getattr(self.entry, "data", None) or {})
        if duration_min is None:
            opt_dur = options.get("auxheat_duration")
            if opt_dur is None:
                opt_dur = data.get("auxheat_duration")
            try:
                duration_min = int(opt_dur) if opt_dur is not None else 30
            except (TypeError, ValueError):
                duration_min = 30
        if target_c is None:
            opt_temp = options.get("auxheat_target_temp")
            if opt_temp is None:
                opt_temp = data.get("auxheat_target_temp")
            try:
                target_c = float(opt_temp) if opt_temp is not None else 21.0
            except (TypeError, ValueError):
                target_c = 21.0
        await self._cariad_cmd(
            vin,
            "command_start_aux_heating",
            duration_min=int(duration_min),
            target_c=float(target_c),
        )

    async def async_stop_aux_heating(self, vin: str) -> None:
        """v1.17.1 — Aux heating stop (no S-PIN per Bruno seq 30)."""
        await self._cariad_cmd(vin, "command_stop_aux_heating")

    async def async_send_destination(
        self,
        vin: str,
        latitude: float,
        longitude: float,
        name: str,
        **address_fields: str,
    ) -> None:
        """v1.17.1 (#36) — Send navigation destination to vehicle.

        SEAT/CUPRA only initially (Bruno-confirmed). Other brands raise
        AttributeError on the client, which Phase 2's
        ``classify_command_failure`` then records as
        ``MISSING_CAPABILITY`` and the user gets a clear notification.
        """
        await self._cariad_cmd(
            vin,
            "command_send_destination",
            latitude=latitude,
            longitude=longitude,
            name=name,
            **address_fields,
        )

    def _ensure_dispatcher(self) -> Any:  # CommandDispatcher (avoid TYPE_CHECKING import)
        """Return ``self._dispatcher``, lazily creating one if missing.

        v1.25.0 PR-D: tests that bypass __init__ via __new__() may not
        have a dispatcher set; this fallback ensures coord-level
        delegations still work. Production __init__ sets it eagerly.
        """
        from ._command_dispatcher import CommandDispatcher  # noqa: PLC0415
        d = getattr(self, "_dispatcher", None)
        if d is None:
            d = CommandDispatcher(self)
            self._dispatcher = d
        return d

    def _get_command_lock(self, vin: str, command_class: str) -> asyncio.Lock:
        """v1.13.0 (#63 Phase 2) — per-VIN per-command-class asyncio.Lock.

        v1.25.0 PR-D: state moved to ``self._dispatcher`` (CommandDispatcher).
        See ``_command_dispatcher.py`` module docstring for refactor plan.
        """
        return self._ensure_dispatcher().get_command_lock(vin, command_class)  # type: ignore[no-any-return]

    def _persist_companion_rate_limit(self) -> None:
        """v2.26.0 (ckomma #21) — persist the companion (ADB) rate-limit backoff.

        So an account lockout survives an HA restart. No-op unless this is a
        companion entry and the value actually changed (avoids churn). The last
        command time goes with it, so a restart keeps the gap between commands.
        """
        from .const import (  # noqa: PLC0415
            CONF_COMPANION_LAST_WRITE_AT,
            CONF_COMPANION_RATE_LIMIT_UNTIL,
        )
        client = getattr(self, "_cariad_client", None)
        until = float(getattr(client, "companion_rate_limited_until", 0.0) or 0.0)
        current = float(self.entry.data.get(CONF_COMPANION_RATE_LIMIT_UNTIL) or 0.0)
        data = {**self.entry.data, CONF_COMPANION_RATE_LIMIT_UNTIL: until}
        last = getattr(client, "companion_last_write_at", 0.0)
        last = float(last) if isinstance(last, (int, float)) else 0.0
        # 0 means no command this run: keep what an earlier run stored.
        written = last and last != float(
            self.entry.data.get(CONF_COMPANION_LAST_WRITE_AT) or 0.0
        )
        if written:
            data[CONF_COMPANION_LAST_WRITE_AT] = last
        if until == current and not written:
            return
        try:
            _self_update_entry(self, data=data)
        except Exception:  # noqa: BLE001
            pass

    def set_companion_read(self, opt_in: str, enabled: bool) -> None:
        """Apply a companion nav-read switch to the running channel."""
        setter = getattr(self._cariad_client, "set_nav_opt_in", None)
        if callable(setter):
            setter(opt_in, enabled)

    async def _apply_companion_transport_flags(self) -> None:
        """Push the wake/sleep and close-app options to the live transport.

        Applied under the channel's screen lock, without rebuilding the channel,
        so the write min-interval and cooldown state are preserved.
        """
        setter = getattr(self._cariad_client, "set_transport_flags", None)
        if not callable(setter):
            return
        from .const import (  # noqa: PLC0415
            CONF_COMPANION_CLOSE_APP,
            CONF_COMPANION_WAKE_SLEEP,
        )

        await setter(
            wake_sleep=bool(self.entry.data.get(CONF_COMPANION_WAKE_SLEEP, False)),
            close_app=bool(self.entry.data.get(CONF_COMPANION_CLOSE_APP, False)),
        )

    def is_companion(self) -> bool:
        """v2.26.0 — True if this entry reads via the companion (ADB) channel."""

        return True

    def companion_lock_allowed(self) -> bool:
        """Whether the options allow locking through the app; read anew for every command."""
        from .const import CONF_COMPANION_ALLOW_LOCK  # noqa: PLC0415

        options = dict(getattr(self.entry, "options", None) or {})
        return bool(options.get(
            CONF_COMPANION_ALLOW_LOCK, self.entry.data.get(CONF_COMPANION_ALLOW_LOCK, False)
        ))

    def _companion_adb_live(self) -> bool:
        """#2826 (donjo3) — True when the ADB Bridge add-on currently has a phone
        connected, read from the /health phase refreshed each poll into
        ``_companion_addon_status`` by ``_refresh_companion_addon_status``. Unknown
        (not probed yet) counts as live, so the connectivity sensor is never forced
        to standby before the first health read; a reachable add-on with no phone
        (``connected`` false / waiting) or an unreachable one counts as not live."""
        st = getattr(self, "_companion_addon_status", None)
        if not isinstance(st, dict):
            return True
        return st.get("connected") is True

    def _companion_skips_nightly_reduction(self) -> bool:
        """#1552 — a companion (ADB) entry reads over local ADB, which has no
        cloud rate limit, so the overnight interval doubling only makes sense
        when its wake/sleep opt-in is on (there the slower cadence also halves
        overnight phone-screen wakes). A dedicated always-awake companion phone
        should keep its daytime cadence at night, so skip the reduction for it."""
        from .const import CONF_COMPANION_WAKE_SLEEP  # noqa: PLC0415

        # Read the toggle exactly like the companion client does (options THEN
        # data — the Options flow writes to entry.options; see _companion_opt).
        wake_sleep = bool(
            self.entry.options.get(
                CONF_COMPANION_WAKE_SLEEP,
                self.entry.data.get(CONF_COMPANION_WAKE_SLEEP, False),
            )
        )
        return not wake_sleep

    def companion_app_sync_interval_s(self) -> float:
        """#968 — the "Synchronise now" interval in seconds, 0 when off.

        Options THEN data, as for the poll interval.
        """
        from .const import (  # noqa: PLC0415
            COMPANION_APP_SYNC_OFF,
            CONF_COMPANION_APP_SYNC_INTERVAL,
            DEFAULT_COMPANION_APP_SYNC_INTERVAL,
            MAX_COMPANION_APP_SYNC_INTERVAL,
            MIN_COMPANION_APP_SYNC_INTERVAL,
        )

        raw = self.entry.options.get(CONF_COMPANION_APP_SYNC_INTERVAL)
        if raw is None:
            raw = self.entry.data.get(
                CONF_COMPANION_APP_SYNC_INTERVAL, DEFAULT_COMPANION_APP_SYNC_INTERVAL
            )
        try:
            minutes = int(raw)
        except (TypeError, ValueError):
            minutes = DEFAULT_COMPANION_APP_SYNC_INTERVAL
        if minutes <= COMPANION_APP_SYNC_OFF:
            return 0.0
        minutes = max(
            MIN_COMPANION_APP_SYNC_INTERVAL,
            min(minutes, MAX_COMPANION_APP_SYNC_INTERVAL),
        )
        return float(minutes * 60)

    async def _companion_app_sync_loop(self) -> None:
        """#968 — tap the app's "Synchronise now" every sync interval.

        Independent of ``_poll_loop``: that one re-reads the app screen, this
        one makes the car send fresh data, then polls once the app has had time
        to receive it. Wakes at least once a minute so a slider change applies
        without a reload. The interval counts from the newest of: the last
        sync attempt (the Force vehicle refresh button's included, so the two
        never wake the car minutes apart), the car's last data (a car that
        sent data on its own, say while driven, needs no tap) and the last
        command tap. The last two survive a restart, so a restart neither
        delays an overdue sync by a full interval nor wakes the car when the
        last sync is recent. With neither known, the first sync waits a full
        interval. Turning the slider from 0 back on starts a fresh interval.

        Every attempt is followed by a screen read, so the App request status
        sensor shows its outcome: after an accepted sync once the car has had
        time to answer, otherwise straight away.
        """
        import time  # noqa: PLC0415

        # A restart counts as a sync only when nothing tells when the car
        # last sent data or was last asked.
        self._companion_last_sync_mono = (
            time.monotonic() if self._companion_sync_basis_age_s() is None else None
        )
        while self._started:
            interval = self.companion_app_sync_interval_s()
            if interval <= 0:
                self._companion_last_sync_mono = time.monotonic()
                await asyncio.sleep(60.0)
                continue
            since = [
                age for age in (
                    None if self._companion_last_sync_mono is None
                    else time.monotonic() - self._companion_last_sync_mono,
                    self._companion_sync_basis_age_s(),
                ) if age is not None
            ]
            remaining = interval - min(since, default=interval)
            if remaining > 0:
                await asyncio.sleep(min(remaining, 60.0))
                continue
            # Stamp here too: a skipped attempt (Read-only Mode, no sync
            # command) returns before the sync stamps the clock, and must
            # still wait a full interval instead of spinning the event loop.
            self._companion_last_sync_mono = time.monotonic()
            outcome = await self.async_companion_sync_vehicle()
            if outcome is None:
                continue
            if outcome:
                await asyncio.sleep(_APP_SYNC_READBACK_S)
            if self._started:
                await self.async_request_refresh()

    def _companion_sync_basis_age_s(self) -> float | None:
        """#968 — seconds since the car last sent data or was last tapped.

        From what survives a restart: the car's sync time in the snapshot (kept
        current by every read) and the persisted last command time, which every
        *Synchronise now* tap sets. None when neither is known. A time in the
        future (a clock step) counts as just now.
        """
        from homeassistant.util import dt as dt_util  # noqa: PLC0415

        from .const import CONF_COMPANION_LAST_WRITE_AT  # noqa: PLC0415

        newest: float | None = None
        for vehicle in self.vehicles.values():
            raw = vehicle.get("companion_app_synced_at") if isinstance(vehicle, dict) else None
            seen = raw if isinstance(raw, datetime) else (
                dt_util.parse_datetime(raw) if isinstance(raw, str) else None
            )
            if seen is not None and seen.tzinfo is not None:
                newest = max(newest or 0.0, seen.timestamp())
        client = getattr(self, "_cariad_client", None)
        written = getattr(client, "companion_last_write_at", 0.0)
        if not isinstance(written, (int, float)) or not written:
            written = self.entry.data.get(CONF_COMPANION_LAST_WRITE_AT) or 0.0
        if isinstance(written, (int, float)) and written:
            newest = max(newest or 0.0, float(written))
        if newest is None:
            return None
        import time  # noqa: PLC0415

        return max(0.0, time.time() - newest)

    async def async_companion_sync_vehicle(self) -> bool | None:
        """#968 — one "Synchronise now".

        True when the app is syncing, False when the attempt was refused (the
        car's request limit, version gate, button not found), None when no
        attempt was made (not a companion entry, Read-only Mode). Never raises:
        the loop tries again next interval, and while the car's power budget is
        used up each try is the probe that notices it is back.
        """
        if self.is_read_only():
            return None
        client = getattr(self, "_cariad_client", None)
        sync = getattr(client, "command_sync_vehicle", None)
        supports = getattr(client, "supports_command", None)
        if sync is None or not callable(supports) or not supports("command_sync_vehicle"):
            return None
        import time  # noqa: PLC0415

        # One clock for the loop and the button: every attempt, tapped or
        # refused, restarts the sync interval.
        self._companion_last_sync_mono = time.monotonic()
        try:
            started = await sync(getattr(client, "_vin", ""))
        except Exception as err:  # noqa: BLE001 - a background sync must not die
            restricted = getattr(getattr(client, "_channel", None), "request_state", None)
            _LOGGER.log(
                logging.INFO if restricted == "restricted" else logging.WARNING,
                "MyCupra Connect: companion vehicle sync skipped: %s", err,
            )
            return False
        finally:
            self._persist_companion_rate_limit()
        _LOGGER.debug(
            "MyCupra Connect: companion vehicle sync %s",
            "requested" if started else "already running in the app",
        )
        return True

    async def async_companion_force_refresh(self) -> None:
        """#968 — Force vehicle refresh button: one "Synchronise now", then a read.

        Like one turn of ``_companion_app_sync_loop``: an accepted sync is read
        back once the car has had time to answer, in the background so the
        press returns after the tap. A refused sync is read at once, so the App
        request status sensor shows why, and the press fails with that reason.
        """
        from homeassistant.exceptions import HomeAssistantError  # noqa: PLC0415

        outcome = await self.async_companion_sync_vehicle()
        if outcome:
            self._companion_background_task(
                self._companion_sync_readback(), f"{DOMAIN}_app_sync_readback"
            )
            return
        await self.async_request_refresh()
        if outcome is False:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="companion_sync_refused",
            )

    async def _companion_sync_readback(self) -> None:
        """Re-read the app once the car has had time to answer a sync.

        The press asked for fresh data, so every detail screen is read, also
        those that otherwise wait for a trip or new car data.
        """
        await asyncio.sleep(_APP_SYNC_READBACK_S)
        if self._started:
            self.companion_walk_details_next()
            await self.async_request_refresh()

    @property
    def companion_addon_status(self) -> dict[str, Any] | None:
        """#968 — the ADB Bridge add-on's last /health phases, or None.

        Per entry (one add-on per companion entry), refreshed by
        ``_refresh_companion_addon_status`` on the poll cadence. The
        "Companion add-on status" sensor reads this. ``None`` before the first
        probe; ``{"unreachable": True}`` when the add-on could not be reached.
        Never carries an IP, serial or token — ``health`` sanitises its output.
        """
        return getattr(self, "_companion_addon_status", None)

    async def _refresh_companion_addon_status(self) -> None:
        """#968 — refresh the add-on's /health phases for the status sensor.

        Runs on the existing poll cadence (no tight loop of its own) and, unlike
        a vehicle read, needs no phone connected: a not-yet-paired add-on still
        answers /health, so the status sensor shows the pairing phase while the
        car read fails. A no-op for every entry that does not reach the phone
        through the add-on. Never raises — a poll must not die on a diagnostic
        probe — and records only the sanitised phases, never an IP/serial/token.
        """
        transport = getattr(getattr(self, "_cariad_client", None), "_transport", None)
        health = getattr(transport, "health", None)
        if not callable(health):
            return
        try:
            self._companion_addon_status = await health()
        except Exception:  # noqa: BLE001 — a status probe must never fail the poll
            # Distinct from "before first probe" (None): the add-on is down, the
            # token is wrong, or the host/port is off — the sensor says so.
            self._companion_addon_status = {"unreachable": True}

    def companion_walk_details_next(self) -> None:
        """#968 — have the next companion read walk every detail it reads.

        Driving data, the parking position and Vehicle Health are otherwise
        read only after a trip or new car data. No-op for a cloud client.
        """
        walk = getattr(self._cariad_client, "walk_details_next_read", None)
        if walk is not None:
            walk()

    def _companion_background_task(self, coro: Any, name: str) -> None:
        """Start a companion background task tied to this config entry, so HA
        cancels it on unload instead of leaving it to tap the phone under the
        reloaded entry."""
        self.entry.async_create_background_task(self.hass, coro, name)

    def _bind_companion_poll_to_entry(self) -> None:
        """Have HA cancel this companion entry's poll loop on unload.

        The loop is started from the hass-scoped setup finish, so it is tied to
        the entry from inside: the running task cancels with the entry's other
        background tasks. Other strategies keep their loop as it was.
        """
        task = asyncio.current_task()
        on_unload = getattr(self.entry, "async_on_unload", None)
        if task is None or not callable(on_unload):
            return

        def _cancel() -> None:
            task.cancel()

        on_unload(_cancel)

    async def async_reset_companion_cooldown(self) -> None:
        """v2.26.0 (ckomma #22) — user-initiated clear of a stuck companion
        failure/rate-limit backoff, then an immediate re-read.

        The channel backs off adaptively after failures and for hours after an
        app rate-limit banner. If the underlying cause is gone (phone rebooted,
        app reopened) the user should not have to wait out the backoff — this
        button clears it and polls now.
        """
        client = getattr(self, "_cariad_client", None)
        reset = getattr(client, "reset_cooldown", None)
        if callable(reset):
            reset()
            # The persisted backoff must go too, else the next restart restores
            # the lockout we just cleared.
            self._persist_companion_rate_limit()
        await self.async_request_refresh()

    def is_structural_read_only(self) -> bool:
        """True when the app screens of this brand are not verified for commands.

        Writes are refused at the channel anyway then (a wrong tap on an
        unconfirmed screen map could hit the wrong control on the car), so no
        command entity is created and the Options-Flow switch changes nothing.
        """
        from .companion.presets import PRESETS  # noqa: PLC0415

        preset = PRESETS.get(str(self.entry.data.get(CONF_BRAND, "")).lower())
        return preset is None or not preset.writable

    def is_read_only(self) -> bool:
        """v1.12.0 (#63) — return True if user enabled Read-only Mode.

        When True, command-bound entity platforms (lock, switch, button,
        climate, number) skip entity creation entirely. Sensor +
        binary_sensor + device_tracker platforms create normal status
        entities. Service calls that would send commands raise
        ServiceValidationError before reaching the API.

        Lookup order: unverified brand (structural) > options (Options Flow) >
        data (initial config) > False default. Pattern matches the existing
        reverse-geocoding opt-in (v1.8.0).

        A brand whose app screens are not verified for commands is read-only
        regardless of the user toggle, see ``is_structural_read_only``.
        """
        if self.is_structural_read_only():
            return True
        options = dict(getattr(self.entry, "options", None) or {})
        data = dict(getattr(self.entry, "data", None) or {})
        # #543 — honour the documented precedence: an explicit Options-Flow
        # value (True OR False) wins over the initial config ``data``. The old
        # OR collapsed both to True, so disabling read-only in the Options Flow
        # was ignored whenever ``data`` had been force-set True at first setup.
        if isinstance(options, dict) and CONF_READ_ONLY in options:
            return options.get(CONF_READ_ONLY) is True
        if isinstance(data, dict) and CONF_READ_ONLY in data:
            return data.get(CONF_READ_ONLY) is True
        return False

    # ── Spritmonitor.de charging log ────────────────────────────────────────

    async def _async_spritmonitor_after_poll(self) -> None:
        """Hand this poll's snapshots to the Spritmonitor sender, if it is on."""
        from .spritmonitor_push import (  # noqa: PLC0415
            SpritmonitorPush,
            settings_of,
        )

        data = dict(getattr(self.entry, "data", None) or {})
        token, targets = settings_of(data)
        if not token or not targets:
            return
        if self._spritmonitor is None:
            self._spritmonitor = SpritmonitorPush(self.hass, self.entry.entry_id)
        with self._vehicles_lock:
            snapshots = {
                vin: dict(self.vehicles[vin])
                for vin in targets
                if isinstance(self.vehicles.get(vin), dict)
            }
        await self._spritmonitor.async_after_poll(snapshots, data)

    # ── v2.15.5 — ABRP (A Better Routeplanner) telemetry push ───────────────

    def _abrp_credentials(
        self, vin: str, *, api_key: str | None = None, token: str | None = None
    ) -> tuple[str, str]:
        """Resolve the ABRP api_key + per-VIN token for *vin*.

        Inline service params win; otherwise fall back to the config-flow
        options. The token option may be a per-VIN dict ``{vin: token}`` or a
        bare single-VIN string. Returns ``("", "")`` when nothing is set.
        Never logs either value.
        """
        from .const import (  # noqa: PLC0415
            CONF_ABRP_API_KEY,
            CONF_ABRP_USER_TOKEN,
        )

        opts = getattr(self.entry, "options", None) or {}
        data = dict(getattr(self.entry, "data", None) or {})

        resolved_key = api_key or opts.get(CONF_ABRP_API_KEY) or data.get(
            CONF_ABRP_API_KEY
        ) or ""

        resolved_token = token or ""
        if not resolved_token:
            stored = opts.get(CONF_ABRP_USER_TOKEN)
            if stored is None:
                stored = data.get(CONF_ABRP_USER_TOKEN)
            if isinstance(stored, dict):
                resolved_token = str(stored.get(vin) or "")
            elif isinstance(stored, str):
                resolved_token = stored
        return str(resolved_key), str(resolved_token)

    async def async_abrp_send(
        self, vin: str, *, api_key: str | None = None, token: str | None = None
    ) -> None:
        """Build + POST the current telemetry for *vin* to ABRP.

        On a successful send the per-VIN fingerprint is recorded so the
        "ABRP data changed" binary sensor flips OFF (idempotent trigger).
        Raises ``HomeAssistantError`` on a missing credential / unknown VIN /
        missing core data / send failure so the service surfaces it; never
        logs the api_key or token.
        """
        from homeassistant.helpers.aiohttp_client import (  # noqa: PLC0415
            async_get_clientsession,
        )

        from . import abrp as _abrp  # noqa: PLC0415

        vehicle = self.vehicles.get(vin)
        if not isinstance(vehicle, dict):
            raise HomeAssistantError(f"Vehicle '…{vin[-6:]}' not found for ABRP send.")

        resolved_key, resolved_token = self._abrp_credentials(
            vin, api_key=api_key, token=token
        )
        if not resolved_key or not resolved_token:
            raise HomeAssistantError(
                "ABRP send needs both an api_key and a per-vehicle token. "
                "Set them in the integration options (ABRP section) or pass "
                "them to the service. "
                f"(api_key={_abrp.redact(resolved_key)}, "
                f"token={_abrp.redact(resolved_token)})"
            )

        # Core field gate: never POST without soc (ABRP rejects it). A state
        # of charge relayed by a held push source counts as absent here: it is
        # not sent to a third party, so there is nothing to upload.
        if not _abrp.has_sendable_soc(vehicle):
            raise HomeAssistantError(
                f"ABRP send skipped for ...{vin[-4:]}: no battery state-of-"
                "charge available yet."
            )

        now_epoch = int(datetime.now(tz=timezone.utc).timestamp())
        sample_utc = _abrp.resolve_sample_utc(vehicle, now_epoch=now_epoch)
        tlm = _abrp.build_tlm(vehicle, sample_utc)

        session = async_get_clientsession(self.hass)
        try:
            await _abrp.send_telemetry(
                session, resolved_key, resolved_token, tlm
            )
        except _abrp.AbrpError as exc:
            # exc text is already credential-free by construction.
            raise HomeAssistantError(str(exc)) from exc

        # Success — record the fingerprint so the data-changed sensor resets.
        self.abrp_last_sent_fingerprint[vin] = _abrp.telemetry_fingerprint(
            vehicle
        )
        # Nudge listeners so the binary sensor re-evaluates immediately.
        self.async_update_listeners()
        _LOGGER.debug("ABRP telemetry sent for ...%s", vin[-4:])

    def _optimistic_set(self, vin: str, fields: dict[str, Any]) -> dict[str, Any]:
        """v1.11.1 (3B-Part-3 — myskoda #832 pattern) — push expected
        post-command values into ``self.vehicles[vin]`` immediately so
        the HA UI reflects the user action without waiting 10–30 s for
        the API roundtrip. Returns a snapshot of the previous values
        so the caller can revert on failure.

        Notifies HA listeners (``async_set_updated_data``) right away —
        the entity ``is_locked`` / ``hvac_mode`` / etc. flips before
        the actual command reaches the backend. Pattern lifted from
        ``skodaconnect/myskoda`` PR #832 ("Optimistic state for lock
        and air-conditioning"), where users complained that the lock
        switch felt unresponsive without it.
        """
        previous: dict[str, Any] = {}
        with self._vehicles_lock:
            current = self.vehicles.get(vin)
            if not isinstance(current, dict):
                return previous
            for key, value in fields.items():
                previous[key] = current.get(key)
                current[key] = value
        # v2.17.2 (#666) — hold these values across the next few polls so a
        # slow backend reflecting the command doesn't snap the UI back.
        import time  # noqa: PLC0415
        expiry = time.monotonic() + _OPTIMISTIC_HOLD_SECONDS
        hold_root = getattr(self, "_optimistic_hold", None)
        if hold_root is None:
            hold_root = self._optimistic_hold = {}
        holds = hold_root.setdefault(vin, {})
        for key, value in fields.items():
            holds[key] = (value, expiry)
        # Push the optimistic snapshot to HA so entities update now.
        try:
            self.async_set_updated_data(dict(self.vehicles))
        except Exception:  # noqa: BLE001
            # async_set_updated_data may be a no-op in some test contexts —
            # the data dict mutation above is what really matters.
            pass
        return previous

    def _optimistic_revert(self, vin: str, previous: dict[str, Any]) -> None:
        """Restore the snapshot returned by ``_optimistic_set`` after a
        failed command. Same notify-after-mutate pattern."""
        if not previous:
            return
        with self._vehicles_lock:
            current = self.vehicles.get(vin)
            if not isinstance(current, dict):
                return
            for key, value in previous.items():
                current[key] = value
        # Command failed → drop the hold so the backend state takes over at once.
        hold_root = getattr(self, "_optimistic_hold", None)
        if hold_root:
            holds = hold_root.get(vin)
            if holds:
                for key in previous:
                    holds.pop(key, None)
                if not holds:
                    hold_root.pop(vin, None)
        try:
            self.async_set_updated_data(dict(self.vehicles))
        except Exception:  # noqa: BLE001
            pass

    def _apply_optimistic_hold(
        self, vin: str, fresh: dict[str, Any]
    ) -> dict[str, Any]:
        """Reconcile a freshly-polled vehicle dict with any optimistic holds.

        For each held key: drop the hold once the window elapses OR the backend
        value matches the optimistic one (confirmed); otherwise keep the
        optimistic value in ``fresh`` so a command's effect doesn't snap back
        while VW's backend catches up (#666). Mutates + returns ``fresh``."""
        hold_root = getattr(self, "_optimistic_hold", None)
        if not hold_root:
            return fresh
        holds = hold_root.get(vin)
        if not holds:
            return fresh
        import time  # noqa: PLC0415
        now = time.monotonic()
        for key in list(holds):
            value, expiry = holds[key]
            if now >= expiry:
                del holds[key]                     # window elapsed → trust backend
            elif key in fresh and fresh[key] == value:
                del holds[key]                     # backend caught up → confirmed
            else:
                # No optimistic key is in CARRY_FORWARD_FIELDS, so none carries a marker.
                fresh[key] = value                 # still pending → hold optimistic
        if not holds:
            hold_root.pop(vin, None)
        return fresh

    async def _cariad_cmd_optimistic(
        self,
        vin: str,
        method: str,
        optimistic: dict[str, Any],
        **kwargs: Any,
    ) -> None:
        """Optimistic-UI variant of ``_cariad_cmd``.

        Sets the expected post-command state immediately, dispatches the
        actual API command, and reverts the UI state on failure. Used by
        actuator wrappers (``async_lock``, ``async_start_climatisation``
        etc.) where the API takes 10–30 s and the UI would otherwise feel
        unresponsive.
        """
        previous = self._optimistic_set(vin, optimistic)
        try:
            await self._cariad_cmd(vin, method, **kwargs)
        except Exception:
            self._optimistic_revert(vin, previous)
            raise

    # Map command-method-name → command-class for per-VIN-per-class lock.
    # v1.13.0 (#63 Phase 2). Same class = mutually-exclusive (e.g. you
    # can't start_climate while stop_climate is mid-flight). Different
    # class = parallel (you CAN unlock while charging command runs).
    _COMMAND_CLASS = {
        "command_lock": "lock",
        "command_unlock": "lock",
        # Porsche tailgate unlock gets its OWN class, not "lock": My Porsche
        # 20.26.37 tracks it in a separate ``TrunkCommandStatus`` state machine
        # alongside the door-lock one, i.e. the backend runs the two in
        # parallel. Folding it into "lock" would make a trunk press sit behind
        # an in-flight lock/unlock for no backend reason.
        "command_unlock_trunk": "trunk",
        "command_start_climate": "climate",
        "command_stop_climate": "climate",
        "command_set_climate_temperature": "climate",
        # v2.10.0 - rich climate-start (Audi + VW EU). Same class as the
        # basic start so the per-VIN lock serializes start <-> rich-start
        # and prevents the user double-firing both in quick succession.
        "command_start_climate_control": "climate",
        "command_start_charging": "charging",
        "command_stop_charging": "charging",
        "command_set_target_soc": "charging",
        "command_set_charge_mode": "charging",
        "command_set_min_soc": "charging",
        "command_set_max_charge_current": "charging",
        # v2.18.0 — battery care caps the top of the charge, so it shares the
        # charging lock: firing it against an in-flight target-SoC change would
        # have the two settings racing on the same backend object.
        "command_set_battery_care": "charging",
        "command_set_battery_care_target": "charging",
        "command_start_window_heating": "window_heating",
        "command_stop_window_heating": "window_heating",
        "command_flash": "flash",
        "command_wake": "wake",
        "command_set_departure_timer": "departure_timer",
        # v1.14.0 (#28) — Audi ICE Remote Engine Start/Stop. Both share
        # the "engine" class so a stop request waits for an in-flight
        # start (and vice versa) instead of overlapping.
        "command_engine_start": "engine",
        "command_engine_stop": "engine",
        # v1.17.1 (Bruno-Collection) — cabin ventilation (SEAT/CUPRA).
        # Separate class from window_heating because the OLA backend
        # accepts both concurrently.
        "command_start_ventilation": "ventilation",
        "command_stop_ventilation": "ventilation",
        # Škoda active ventilation — own lock class (a Škoda car never also
        # carries the SEAT/CUPRA "ventilation" command).
        "command_start_active_ventilation": "active_ventilation",
        "command_stop_active_ventilation": "active_ventilation",
        # v1.17.1 (Bruno-Collection + pycupra) — Webasto aux heating.
        # SEAT/CUPRA only. Separate "aux_heating" class so it doesn't
        # block normal climatisation commands.
        "command_start_aux_heating": "aux_heating",
        "command_stop_aux_heating": "aux_heating",
        # v1.17.1 (#36) — Navigation send-destination. Own class so it
        # doesn't serialise with other commands (it's a fire-and-forget
        # PUT, no need to coordinate with locks/climate/etc.).
        "command_send_destination": "destination",
    }

    async def _cariad_cmd(self, vin: str, method: str, **kwargs: Any) -> None:
        """Dispatch a command to the companion client then refresh state.

        v1.13.0 (#63 Phase 2) — wraps every command in a per-VIN
        per-command-class asyncio.Lock with 60s timeout. Prevents
        double-click storms from tapping through the app twice at once.
        """
        if self._cariad_client is None:
            _LOGGER.error("MyCupra Connect: no companion client — cannot execute %s", method)
            return
        # v1.13.0 (#63 Phase 2) — acquire per-VIN per-class lock.
        # Different classes (lock / climate / charging / etc.) can run
        # in parallel; same-class commands serialize. asyncio.timeout
        # (Python 3.11+) prevents deadlock if a hung command never
        # releases the lock — after 60s we proceed anyway.
        cmd_class = self._COMMAND_CLASS.get(method, method)
        lock = self._get_command_lock(vin, cmd_class)
        # b7 (grounded audit P1-1) — time only LOCK ACQUISITION, never command
        # execution. The old code wrapped the whole dispatch (which included a full
        # multi-VIN async_request_refresh) in a 60s timeout, so a slow / multi-VIN /
        # portal account blew the budget and then RE-DISPATCHED the physical command
        # UNLOCKED → a non-idempotent charge/unlock/aux-heat was sent to the car
        # TWICE. No competitor re-issues on timeout. On a contended lock we now
        # surface a soft "busy" error and never re-send; the refresh moved out of
        # the locked/timed section entirely (see below).
        try:
            await asyncio.wait_for(lock.acquire(), _COMMAND_LOCK_TIMEOUT)
        except TimeoutError:
            _LOGGER.warning(
                "MyCupra Connect: %s(%s) skipped — another same-class command is "
                "still running after %ss",
                method, mask_vin(vin), _COMMAND_LOCK_TIMEOUT,
            )
            raise HomeAssistantError(
                f"{method} skipped: another command for this vehicle is still "
                "in progress"
            ) from None
        try:
            # Read-only Mode applies without a reload, so a control created
            # before it was switched on (or a command queued on this lock)
            # still lands here: refuse it at the last step before the car.
            if self.is_read_only():
                raise ServiceValidationError(
                    "Read-only mode is enabled. Disable it in the integration "
                    "options to send vehicle commands.",
                    translation_domain=DOMAIN,
                    translation_key="read_only_mode_active",
                )
            await self._dispatch_cmd_locked(vin, method, **kwargs)
        finally:
            lock.release()
            # A companion command can trip the request-limit pause and stamps
            # the command gap; persist both now, not on the next poll, so a
            # restart in between keeps them. No-op for other channels.
            self._persist_companion_rate_limit()
        # b7 — refresh AFTER the command completes, OUTSIDE the lock and the
        # command's own error scope. A refresh/portal error must never be recorded as
        # a command failure (P2-twin) nor surfaced as a failed button press, and the
        # heavy multi-VIN refresh must not count against the command-lock budget (that
        # coupling is what used to trip the 60 s timeout). Awaited so callers still see
        # fresh state on return, but in its own guard so it can't masquerade as a
        # command error. Only reached on success — a failed dispatch re-raises out of
        # the finally above, exactly as before.
        try:
            await self.async_request_refresh()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "MyCupra Connect: post-command refresh failed for %s(%s) [%s]",
                method, mask_vin(vin), type(exc).__name__,
            )

    async def _dispatch_cmd_locked(self, vin: str, method: str, **kwargs: Any) -> None:
        """Run the command. The per-VIN per-class lock is already held.

        A refusal the client explains (``VehicleCommandError``) becomes a
        ``ServiceValidationError`` for the user. Everything else is re-raised
        unchanged, so a programming error stays visible as one.
        """
        from .cariad.exceptions import VehicleCommandError  # noqa: PLC0415

        try:
            await getattr(self._cariad_client, method)(vin, **kwargs)
        except VehicleCommandError as err:
            # The reason is prose written for the owner and is shown to them,
            # so it may go to the log as well.
            _LOGGER.error("MyCupra Connect: %s(%s) failed: %s", method, mask_vin(vin), err)
            # A refusal that carries its own translation (rule 9, an app build
            # not verified for commands) keeps it.
            cause = err.__cause__
            key = getattr(cause, "translation_key", None)
            if isinstance(key, str):
                raise ServiceValidationError(
                    str(err),
                    translation_domain=DOMAIN,
                    translation_key=key,
                    translation_placeholders=getattr(cause, "translation_placeholders", None),
                ) from err
            raise ServiceValidationError(str(err)) from err
        except Exception as err:
            # Class only: the text of an arbitrary error can carry a host.
            _LOGGER.error(
                "MyCupra Connect: %s(%s) failed: %s",
                method, mask_vin(vin), type(err).__name__,
            )
            raise
        _LOGGER.debug("MyCupra Connect: %s(%s) OK", method, mask_vin(vin))

    async def async_set_charge_mode(self, vin: str, mode: str) -> None:
        """Set charging mode (MANUAL / TIMER / PREFERRED_CHARGING_TIMES)."""
        await self._cariad_cmd(vin, "command_set_charge_mode", mode=mode)

    async def async_set_min_soc(self, vin: str, min_soc: int) -> None:
        """Set minimum SoC for PHEV departure timer."""
        await self._cariad_cmd(vin, "command_set_min_soc", min_soc=min_soc)

    async def async_set_max_charge_current(self, vin: str, ampere: int) -> None:
        """Set max AC charge current in Amperes.

        v1.12.0 (#91 follow-up) — actual API call now wired (was raise
        ServiceValidationError pre-1.12.0 because the CARIAD command
        didn't exist). Goes through ``_cariad_cmd`` so v1.10.1 parse-
        guard + v1.9.1 FeatureState auto-recording apply.
        """
        await self._cariad_cmd(vin, "command_set_max_charge_current", ampere=ampere)

    async def async_start_window_heating(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI for window heating switch.
        await self._cariad_cmd_optimistic(
            vin, "command_start_window_heating",
            optimistic={"window_heating_front": True, "window_heating_back": True},
        )

    async def async_stop_window_heating(self, vin: str) -> None:
        # v1.11.1 (3B-Part-3) — optimistic UI.
        await self._cariad_cmd_optimistic(
            vin, "command_stop_window_heating",
            optimistic={"window_heating_front": False, "window_heating_back": False},
        )

    async def async_wake_vehicle(self, vin: str) -> None:
        # v1.12.0 (#55) — wake_count_today counter + soft cap.
        #
        # The vehicle limits remote wake-ups per day (typically 3-5,
        # depending on backend) to protect the 12V battery. Once
        # exceeded the car silently ignores wake requests until midnight.
        # Pre-1.12.0 we polled blindly; now:
        #
        # 1. Track per-VIN wake count today (UTC midnight reset)
        # 2. Soft-cap at ``_WAKE_BUDGET_PER_DAY`` (default 3) — raise
        #    ServiceValidationError before hitting the API to spare a
        #    pointless wake attempt that would just fail
        #
        # Hard cap is conservative — users who want 5 can override via
        # service call directly (this method only protects automations
        # from runaway loops). The "max 3/day" mirrors what upstream
        # CC-* maintainers documented for the underlying backend limits.
        from datetime import datetime, timezone  # noqa: PLC0415

        now = datetime.now(tz=timezone.utc)
        today = now.date()
        # v1.13.0 (#63 Phase 3) — 5-minute anti-double-click cooldown
        # per VIN. Catches "user pressed wake button twice quickly" or
        # automation-bug repeat triggers BEFORE incrementing the daily
        # budget. In-memory only (restart resets — that's fine, restart
        # is intentional).
        # v1.25.0 PR-D: state moved to ``self._dispatcher`` (CommandDispatcher).
        last_at = self._ensure_dispatcher()._wake_last_at.get(vin)
        if last_at is not None and (now - last_at) < _WAKE_COOLDOWN:
            remaining_s = int((_WAKE_COOLDOWN - (now - last_at)).total_seconds())
            _LOGGER.warning(
                "MyCupra Connect: wake cooldown active for %s (%ds remaining). "
                "Last wake at %s. Refusing to spare 12V battery.",
                mask_vin(vin), remaining_s, last_at.isoformat(timespec="seconds"),
            )
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="wake_cooldown_active",
                translation_placeholders={
                    "remaining_s": str(remaining_s),
                    "cooldown_min": str(int(_WAKE_COOLDOWN.total_seconds() // 60)),
                },
            )

        if not hasattr(self, "_wake_counts"):
            self._wake_counts: dict[str, tuple[Any, int]] = {}
        last_date, count = self._wake_counts.get(vin, (today, 0))
        if last_date != today:
            count = 0
            last_date = today
        if count >= _WAKE_BUDGET_PER_DAY:
            _LOGGER.warning(
                "MyCupra Connect: wake budget exhausted for %s (%d/%d today). "
                "Refusing further wake calls until midnight UTC to protect "
                "the 12V battery.",
                mask_vin(vin), count, _WAKE_BUDGET_PER_DAY,
            )
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="wake_budget_exhausted",
                translation_placeholders={
                    "count": str(count),
                    "budget": str(_WAKE_BUDGET_PER_DAY),
                },
            )
        # Increment optimistically — if the API call fails we DON'T
        # decrement (the wake-attempt itself counted from the backend's
        # perspective, e.g. it still got logged + may still have woken
        # the modem partially).
        count += 1
        self._wake_counts[vin] = (today, count)
        # v1.13.0 (#63 Phase 3) — record cooldown timestamp.
        # v1.25.0 PR-D: state moved to dispatcher.
        self._ensure_dispatcher()._wake_last_at[vin] = now
        # Push count into vehicle data so the sensor sees it on next read.
        with self._vehicles_lock:
            current = self.vehicles.get(vin)
            if isinstance(current, dict):
                current["wake_count_today"] = count
        try:
            self.async_set_updated_data(dict(self.vehicles))
        except Exception:  # noqa: BLE001
            pass
        await self._cariad_cmd(vin, "command_wake")
