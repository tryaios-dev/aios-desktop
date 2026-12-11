"""Version 2: the fixed checks over the logs Windows writes, and each program's history.

Rules make the findings here too; the model only explains (B7). Each check is fixed in the code:
nothing is fetched while it runs, and no rule can run code (R10).

* ``failed_sign_ins`` (F7): at least ``SIGN_IN_ATTEMPTS`` failed sign-ins from one place within
  ``SIGN_IN_WINDOW``, tried from another computer (over the network, or Remote Desktop). Typing a
  wrong PIN at this computer is not a finding: it says nothing about where an attempt came from.
* ``port_scan`` (F8): one place tried at least ``SCAN_PORTS`` different closed ports within
  ``SCAN_WINDOW``.
* ``blocked_knocks`` (F8): one place was blocked at least ``KNOCKS`` times within ``KNOCK_WINDOW``,
  and it was not a port scan.

A burst can start in one check and end in the next, so the last ``RECENT`` of each log is kept
and read again with the new entries. A finding keeps the busiest stretch seen from its place; a
later, separate stretch takes its place and is marked new again. Findings from the logs stay
``KEEP_DAYS`` after the stretch ended (R7).

The history (F6) keeps, for each program, where it connected on each of the last ``KEEP_DAYS``
days: from the checks every 15 minutes, and, once administrator mode is on, from the activity log
(every connection, and the site names it looked up). No account name and nothing about files is
read or kept (R11).
"""

import ipaddress
import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PureWindowsPath

from aios_backend.apps.network_security.rules import KEEP_DAYS, finding_id
from aios_backend.apps.network_security.schemas import (
    BlockedEvent,
    BurstOut,
    ConnectedOut,
    DestinationOut,
    FindingKind,
    FindingOut,
    ProgramHistoryOut,
    Recent,
    SignInEvent,
)
from aios_common.platforms.network import Place

SIGN_IN_ATTEMPTS = 10
SIGN_IN_WINDOW = timedelta(minutes=10)
# 3: over the network (file sharing); 8: over the network, password in clear; 10: Remote Desktop.
FROM_ELSEWHERE = frozenset({3, 8, 10})
SCAN_PORTS = 10
SCAN_WINDOW = timedelta(minutes=1)
KNOCKS = 20
KNOCK_WINDOW = timedelta(minutes=10)
RECENT = timedelta(minutes=10)
MAX_RECENT = 5_000
MAX_PORTS = 20
LOG_KINDS: frozenset[FindingKind] = frozenset({"failed_sign_ins", "port_scan", "blocked_knocks"})
MAX_PROGRAMS = 200
MAX_DESTINATIONS = 100
MAX_NAMES = 5
NIGHT_HOURS = range(0, 6)


@dataclass(frozen=True)
class _Stretch:
    events: Sequence[SignInEvent | BlockedEvent]
    score: int


def keep_recent(
    old: Recent, sign_ins: Iterable[SignInEvent], blocked: Iterable[BlockedEvent]
) -> Recent:
    """The last minutes kept from the check before, with this check's new entries: what the
    checks read. An entry read twice counts once."""
    return Recent(
        sign_ins=_unique([*old.sign_ins, *sign_ins]), blocked=_unique([*old.blocked, *blocked])
    )


def tail(recent: Recent) -> Recent:
    """What the next check reads again: the last ``RECENT`` of each log, counted back from its
    newest entry (not from now: the first read goes back a day)."""
    return Recent(sign_ins=_last(recent.sign_ins), blocked=_last(recent.blocked))


def _last[E: (SignInEvent, BlockedEvent)](events: list[E]) -> list[E]:
    if not events:
        return []
    since = events[-1].at - RECENT
    return [e for e in events if e.at >= since][-MAX_RECENT:]


def _unique[E: (SignInEvent, BlockedEvent)](events: list[E]) -> list[E]:
    found = {e.model_dump_json(): e for e in events}  # a re-read entry is one entry
    return sorted(found.values(), key=lambda e: e.at)


def _best[E: (SignInEvent, BlockedEvent)](
    events: list[E], window: timedelta, score: Callable[[list[E]], int]
) -> _Stretch | None:
    """The stretch no longer than ``window`` with the highest ``score``."""
    events = sorted(events, key=lambda e: e.at)
    best: _Stretch | None = None
    start = 0
    for end in range(len(events)):
        while events[end].at - events[start].at > window:
            start += 1
        part = events[start : end + 1]
        value = score(part)
        if best is None or value > best.score:
            best = _Stretch(part, value)
    return best


def _minutes(a: datetime, b: datetime) -> int:
    return max(1, math.ceil((b - a).total_seconds() / 60))


def _where(e: SignInEvent | BlockedEvent) -> str:
    if isinstance(e, SignInEvent):
        return e.source or (f"name:{e.workstation.lower()}" if e.workstation else "unknown")
    return e.source


def sign_in_bursts(events: Iterable[SignInEvent]) -> list[BurstOut]:
    by_place: dict[str, list[SignInEvent]] = defaultdict(list)
    for e in events:
        if e.logon_type in FROM_ELSEWHERE:
            by_place[_where(e)].append(e)
    out = []
    for found in by_place.values():
        best = _best(found, SIGN_IN_WINDOW, len)
        if best is None or best.score < SIGN_IN_ATTEMPTS:
            continue
        part = [e for e in best.events if isinstance(e, SignInEvent)]
        first, last = part[0], part[-1]
        names = Counter(e.workstation for e in part if e.workstation)
        out.append(
            BurstOut(
                source=first.source,
                place=first.place,
                workstation=names.most_common(1)[0][0] if names else None,
                count=len(part),
                started_at=first.at,
                ended_at=last.at,
                minutes=_minutes(first.at, last.at),
                logon_types=sorted({e.logon_type for e in part}),
                unknown_accounts=sum(e.unknown_account for e in part),
            )
        )
    return out


def blocked_bursts(events: Iterable[BlockedEvent]) -> list[tuple[FindingKind, BurstOut]]:
    by_place: dict[str, list[BlockedEvent]] = defaultdict(list)
    for e in events:
        by_place[e.source].append(e)
    out: list[tuple[FindingKind, BurstOut]] = []
    for found in by_place.values():
        scan = _best(found, SCAN_WINDOW, lambda part: len({e.port for e in part}))
        if scan is not None and scan.score >= SCAN_PORTS:
            out.append(("port_scan", _blocked_burst(scan.events)))
            continue
        knocks = _best(found, KNOCK_WINDOW, len)
        if knocks is not None and knocks.score >= KNOCKS:
            out.append(("blocked_knocks", _blocked_burst(knocks.events)))
    return out


def _blocked_burst(events: Sequence[SignInEvent | BlockedEvent]) -> BurstOut:
    part = [e for e in events if isinstance(e, BlockedEvent)]
    first, last = part[0], part[-1]
    ports = sorted({e.port for e in part if e.port is not None})
    return BurstOut(
        source=first.source,
        place=first.place,
        count=len(part),
        started_at=first.at,
        ended_at=last.at,
        minutes=_minutes(first.at, last.at),
        ports=ports[:MAX_PORTS],
        more_ports=max(0, len(ports) - MAX_PORTS),
        protocols=sorted({e.protocol for e in part}),
    )


def log_findings(
    recent: Recent, before: list[FindingOut], now: datetime
) -> tuple[list[FindingOut], bool]:
    """The findings from the logs: those kept, updated with the bursts in ``recent``. True if
    one is new or marked new again."""
    kept = {f.id: f for f in before if f.kind in LOG_KINDS}
    fresh = False
    found: list[tuple[FindingKind, BurstOut]] = [
        ("failed_sign_ins", b) for b in sign_in_bursts(recent.sign_ins)
    ] + blocked_bursts(recent.blocked)
    for kind, burst in found:
        place = burst.source or (f"name:{burst.workstation}" if burst.workstation else "unknown")
        fid = finding_id(f"{kind}:{place.lower()}")
        old = kept.get(fid)
        if old is not None and old.burst is not None and burst.started_at <= old.burst.ended_at:
            # The same stretch, seen again with more of it: keep the busiest view of it.
            if burst.count <= old.burst.count:
                continue
            kept[fid] = old.model_copy(update={"burst": burst, "last_seen": burst.ended_at})
            continue
        fresh = True
        kept[fid] = FindingOut(
            id=fid,
            kind=kind,
            label="new",
            first_seen=old.first_seen if old is not None else burst.started_at,
            last_seen=burst.ended_at,
            burst=burst,
        )
    oldest = now - timedelta(days=KEEP_DAYS)
    return [f for f in kept.values() if f.last_seen >= oldest], fresh


# ---- history (F6) ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Seen:
    """One program seen connected to one address."""

    at: datetime
    key: str
    name: str
    path: str | None
    address: str
    port: int
    place: Place


def program_key(path: str | None, name: str) -> str:
    """The same key version 1 gives a program with no services: its file, in lower case."""
    return (path or f"name:{name}").lower()


def from_checks(connected: Iterable[ConnectedOut], now: datetime) -> list[Seen]:
    return [
        Seen(now, c.program.key, c.program.name, c.program.path, r.address, r.port, r.place)
        for c in connected
        if not c.program.own
        for r in c.remotes
    ]


def add_history(
    history: list[ProgramHistoryOut],
    seen: Iterable[Seen],
    names: dict[tuple[str, str], set[str]],
    now: datetime,
) -> list[ProgramHistoryOut]:
    """``history`` with ``seen`` added, and days older than ``KEEP_DAYS`` gone. ``names``: the
    site names each program (key) looked up that gave an address."""
    programs = {p.key: p.model_copy(deep=True) for p in history}
    for s in seen:
        if to_everyone(s.address):
            continue  # an announcement to every device on the network, not a place it talks to
        program = programs.get(s.key)
        if program is None:
            program = ProgramHistoryOut(key=s.key, name=s.name, path=s.path, destinations=[])
            programs[s.key] = program
        dest = next(
            (d for d in program.destinations if d.address == s.address and d.port == s.port), None
        )
        if dest is None:
            dest = DestinationOut(
                address=s.address, port=s.port, place=s.place, first_seen=s.at, last_seen=s.at
            )
            program.destinations.append(dest)
        day = s.at.astimezone().date().isoformat()
        dest.days[day] = dest.days.get(day, 0) + 1
        if s.at.astimezone().hour in NIGHT_HOURS:
            dest.night += 1
        dest.first_seen = min(dest.first_seen, s.at)
        dest.last_seen = max(dest.last_seen, s.at)
        found = names.get((s.key, s.address), set())
        dest.names = sorted(set(dest.names) | found)[:MAX_NAMES]
    oldest_day = (now - timedelta(days=KEEP_DAYS)).astimezone().date().isoformat()
    oldest = now - timedelta(days=KEEP_DAYS)
    out = []
    for program in programs.values():
        kept = []
        for d in program.destinations:
            d.days = {day: n for day, n in d.days.items() if day >= oldest_day}
            if d.days and d.last_seen >= oldest:
                d.first_seen = max(d.first_seen, oldest)
                kept.append(d)
        kept.sort(key=lambda d: d.last_seen, reverse=True)
        program.more_destinations = max(0, len(kept) - MAX_DESTINATIONS)
        program.destinations = kept[:MAX_DESTINATIONS]
        if program.destinations:
            out.append(program)
    out.sort(key=lambda p: max(d.last_seen for d in p.destinations), reverse=True)
    return out[:MAX_PROGRAMS]


def to_everyone(address: str) -> bool:
    """Multicast and broadcast: sent to every device on the network (224.0.0.251 and ff02::fb
    are how devices announce themselves, found on the VM), not a place a program talks to."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    return ip.is_multicast or address == "255.255.255.255"


def has_old(history: list[ProgramHistoryOut], now: datetime) -> bool:
    """Whether any day in ``history`` is older than ``KEEP_DAYS``."""
    oldest_day = (now - timedelta(days=KEEP_DAYS)).astimezone().date().isoformat()
    return any(day < oldest_day for p in history for d in p.destinations for day in d.days)


def site_names(
    lookups: Iterable[tuple[str, str, Sequence[str]]],
) -> dict[tuple[str, str], set[str]]:
    """(program key, address) to the names that program looked up that gave the address."""
    out: dict[tuple[str, str], set[str]] = defaultdict(set)
    for key, name, addresses in lookups:
        for address in addresses:
            out[(key, address)].add(name)
    return out


def name_of(path: str | None, fallback: str) -> str:
    return PureWindowsPath(path).name if path else fallback
