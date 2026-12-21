"""What the Network security skill reads on this computer, and the part every OS shares.

Read-only, and never with administrator rights (R2): the connections and the ports programs
listen on come from the OS's own tables through psutil; what only Windows can say (who published a
program, the firewall, shared folders) comes from ``windows_network``. Nothing here goes online
(R3) and nothing here is logged: program names, folders and addresses are Restricted data (R4).

A value that could not be read is ``None`` and the reason is in ``Reading.unchecked`` (R6): never
a guess, never "nothing there". TCP only: a UDP socket does not say where it talks to.
"""

import ipaddress
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING, Literal

import psutil

if TYPE_CHECKING:
    from psutil._ntuples import sconn


# "logs": the logs the OS writes, read in version 2 once administrator mode is on (network_logs).
Part = Literal["connected", "listening", "firewall", "sharing", "logs"]
PARTS: tuple[Part, ...] = ("connected", "listening", "firewall", "sharing")
Place = Literal["internet", "local_network"]
Scope = Literal["this_computer", "network"]
PublisherStatus = Literal["named", "none", "invalid", "unknown"]
Rights = Literal["read", "change", "full"]
FirewallKind = Literal["domain", "private", "public"]
# Why something could not be read. The UI words each one.
Reason = Literal[
    "needs_administrator",  # Windows shows it only to an administrator
    "access_denied",  # Windows refused, for another reason
    "not_this_os",  # a development computer: only Windows has it
    "timeout",  # Windows did not answer in time
    "failed",  # Windows answered with an error
    "not_on",  # a log administrator mode did not switch on (or it is off)
    "overwritten",  # a full log deleted entries before AIOS read them
]

# Enough for any real computer; a computer with more still gets a check, cut at these.
MAX_PROGRAMS = 300
MAX_REMOTES = 50
MAX_SHARES = 100
MAX_ACCESS = 30
MAX_TEXT = 1024
OWN_KEY = "aios"

# Your own network, as opposed to the internet: private ranges, link-local, multicast and the
# IPv6 unique-local range. 100.64.0.0/10 (the internet provider's shared range) is the internet.
_LOCAL = tuple(
    ipaddress.ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "224.0.0.0/4",
        "255.255.255.255/32",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
)


@dataclass(frozen=True)
class Publisher:
    """``named``: a valid signature, with the signer's name. ``none``: the program names no
    publisher (not signed). ``invalid``: signed, but the signature does not check out.
    ``unknown``: could not be read."""

    status: PublisherStatus
    name: str | None = None


UNKNOWN_PUBLISHER = Publisher("unknown")


@dataclass(frozen=True)
class Program:
    key: str  # the same program gets the same key at every check
    name: str  # "updater.exe"; "System" for Windows itself
    path: str | None  # the program's file; None: could not be read
    services: tuple[str, ...] = ()  # the Windows services a shared host process runs
    publisher: Publisher = UNKNOWN_PUBLISHER
    own: bool = False  # AIOS itself, all its processes as one


@dataclass(frozen=True)
class Remote:
    address: str
    port: int
    place: Place


@dataclass(frozen=True)
class Connected:
    program: Program
    remotes: tuple[Remote, ...]
    more_remotes: int = 0  # beyond MAX_REMOTES


@dataclass(frozen=True)
class Listening:
    program: Program
    port: int
    scope: Scope


@dataclass(frozen=True)
class FirewallProfile:
    kind: FirewallKind
    on: bool | None  # None: could not be read


@dataclass(frozen=True)
class Firewall:
    profiles: tuple[FirewallProfile, ...]
    # Firewalls of other makers that Windows Security reports as on; None: could not be read.
    others: tuple[str, ...] | None
    # The kinds of network the computer is connected to now (none when offline); None: could
    # not be read.
    current: tuple[FirewallKind, ...] | None = None


@dataclass(frozen=True)
class Access:
    who: str  # as Windows names it on this computer ("Everyone", "Jeder")
    sid: str  # the same in every language: S-1-1-0 is everyone
    rights: Rights


@dataclass(frozen=True)
class Share:
    name: str
    path: str | None
    share_access: tuple[Access, ...] | None  # None: could not be read
    file_access: tuple[Access, ...] | None


@dataclass(frozen=True)
class Unchecked:
    part: Part
    reason: Reason
    item: str | None = None  # the share or program it is about; None: the whole part


@dataclass(frozen=True)
class Reading:
    connected: tuple[Connected, ...]
    listening: tuple[Listening, ...]
    firewall: Firewall | None
    shares: tuple[Share, ...] | None
    unchecked: tuple[Unchecked, ...] = ()


@dataclass
class Extras:
    """What only the OS's own tools say, filled in by a platform's reader."""

    publishers: dict[str, Publisher] = field(default_factory=dict)  # by program path
    firewall: Firewall | None = None
    shares: tuple[Share, ...] | None = None
    unchecked: list[Unchecked] = field(default_factory=list)


class Stopped(Exception):
    """The check was stopped (the skill was switched off)."""


def place_of(address: str) -> Place | None:
    """Where an address is; None for this computer itself (left out, NS9)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return "internet"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_unspecified:
        return None
    if any(ip.version == n.version and ip in n for n in _LOCAL):
        return "local_network"
    return "internet"


def scope_of(address: str) -> Scope:
    """A program bound to a loopback address can only be reached from this computer."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return "network"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return "this_computer" if ip.is_loopback else "network"


def _text(value: str) -> str:
    return value[:MAX_TEXT]


class NetworkReader:
    """Reads the connections and listening ports (psutil). A platform adds ``services`` and
    ``extras``; this base reads neither, and says so in ``unchecked``."""

    def __init__(self, own_pids: Iterable[int] = ()) -> None:
        self.own_pids = frozenset(own_pids)

    # ---- what a platform adds ------------------------------------------------------------
    def services(self) -> dict[int, tuple[str, ...]]:
        """The services each shared host process runs, by process id."""
        return {}

    def extras(self, paths: list[str], stop: threading.Event) -> Extras:
        """Publishers of ``paths``, the firewall and shared folders."""
        return Extras(
            unchecked=[
                Unchecked("firewall", "not_this_os"),
                Unchecked("sharing", "not_this_os"),
            ]
        )

    def sockets(self) -> list["sconn"]:
        """The OS's table of TCP connections and listening ports. ``psutil.AccessDenied`` when
        it cannot be read."""
        return psutil.net_connections(kind="tcp")

    # ---- the check -----------------------------------------------------------------------
    def read(self, on_part: Callable[[Part], None], stop: threading.Event) -> Reading:
        """Every part in turn; ``on_part`` is told before each starts. ``Stopped`` once
        ``stop`` is set."""

        def begin(part: Part) -> None:
            if stop.is_set():
                raise Stopped
            on_part(part)

        unchecked: list[Unchecked] = []
        begin("connected")
        programs = _Programs(self.own_pids, self.services())
        try:
            sockets = self.sockets()
        except psutil.AccessDenied:
            sockets = []
            unchecked += [Unchecked("connected", "access_denied")]
            unchecked += [Unchecked("listening", "access_denied")]
        connected = _connected(sockets, programs)
        begin("listening")
        listening = _listening(sockets, programs)
        begin("firewall")
        paths = sorted({p.path for p in programs.all() if p.path and not p.own})
        extras = self.extras(paths, stop)
        if stop.is_set():
            raise Stopped
        on_part("sharing")  # read with the firewall, in the same call
        unchecked += extras.unchecked
        named = {k: _with_publisher(p, extras.publishers) for k, p in programs.by_key.items()}
        return Reading(
            connected=tuple(
                Connected(named[c.program.key], c.remotes, c.more_remotes) for c in connected
            ),
            listening=tuple(Listening(named[x.program.key], x.port, x.scope) for x in listening),
            firewall=extras.firewall,
            shares=extras.shares,
            unchecked=tuple(unchecked),
        )


def _with_publisher(p: Program, publishers: dict[str, Publisher]) -> Program:
    if p.own or p.path is None:
        return p
    found = publishers.get(p.path)
    if found is None:
        return p
    return Program(p.key, p.name, p.path, p.services, found, p.own)


class _Programs:
    """One Program per running program, by process id; AIOS's processes are one program."""

    def __init__(self, own_pids: frozenset[int], services: dict[int, tuple[str, ...]]) -> None:
        self._own = own_pids
        self._services = services
        self._by_pid: dict[int, Program | None] = {}
        self.by_key: dict[str, Program] = {}

    def all(self) -> list[Program]:
        return list(self.by_key.values())

    def get(self, pid: int | None) -> Program | None:
        if not pid:  # 0: the connection has no process any more
            return None
        if pid not in self._by_pid:
            self._by_pid[pid] = self._read(pid)
        return self._by_pid[pid]

    def _read(self, pid: int) -> Program | None:
        if pid in self._own:
            program = Program(OWN_KEY, "AIOS", None, own=True)
        else:
            try:
                proc = psutil.Process(pid)
                name = _text(proc.name() or "")
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                return None
            except psutil.AccessDenied:
                name = ""
            try:
                path: str | None = _text(proc.exe()) or None
            except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess, OSError):
                path = None
            if not name:
                name = PureWindowsPath(path).name if path else f"process {pid}"
            services = self._services.get(pid, ())
            identity = (path or f"name:{name}").lower()
            key = f"{identity}|{','.join(sorted(services))}" if services else identity
            program = Program(key, name, path, services)
        if program.key not in self.by_key:
            if len(self.by_key) >= MAX_PROGRAMS:
                return None
            self.by_key[program.key] = program
        return self.by_key[program.key]


def _connected(sockets: list["sconn"], programs: _Programs) -> list[Connected]:
    remotes: dict[str, dict[tuple[str, int], Remote]] = {}
    for s in sockets:
        if s.status not in (psutil.CONN_ESTABLISHED, psutil.CONN_SYN_SENT) or not s.raddr:
            continue
        place = place_of(s.raddr.ip)
        if place is None:
            continue
        program = programs.get(s.pid)
        if program is None:
            continue
        found = remotes.setdefault(program.key, {})
        found[(s.raddr.ip, s.raddr.port)] = Remote(s.raddr.ip, s.raddr.port, place)
    out = []
    for key, found in remotes.items():
        ordered = sorted(found.values(), key=lambda r: (r.place != "internet", r.address, r.port))
        out.append(
            Connected(
                programs.by_key[key],
                tuple(ordered[:MAX_REMOTES]),
                max(0, len(ordered) - MAX_REMOTES),
            )
        )
    return sorted(out, key=lambda c: c.program.name.lower())


def _listening(sockets: list["sconn"], programs: _Programs) -> list[Listening]:
    found: dict[tuple[str, int], Listening] = {}
    for s in sockets:
        if s.status != psutil.CONN_LISTEN or not s.laddr:
            continue
        program = programs.get(s.pid)
        if program is None:
            continue
        scope = scope_of(s.laddr.ip)
        key = (program.key, s.laddr.port)
        before = found.get(key)
        if before is None or (before.scope == "this_computer" and scope == "network"):
            found[key] = Listening(program, s.laddr.port, scope)
    return sorted(found.values(), key=lambda x: (x.scope != "network", x.port))
