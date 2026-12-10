"""The rules that turn what a check read into findings. No AI model: rules make the findings.

Version 1 compares with the last check only (no history). A finding, once made, stays while what
it is about is still seen, with the label it got then; it goes when that is no longer seen. The
rules are kept few on purpose: a Windows computer always has programs listening for Windows' own
use, and flagging those would hide what is worth a look.

* ``unsigned_program_connected``: a program that names no publisher (or whose signature does not
  check out) is connected, and was not connected at the last check. At the first check (after
  adding the skill or deleting the findings) every such program counts: one already running is
  the one most worth a look. A program whose publisher could not be read is not flagged: not
  knowing is not a finding.
* ``listening_on_network``: a program listens on the network on a port used to reach a computer
  from outside (file sharing, Remote Desktop, remote shells), or names no publisher.
* ``firewall_off``: Windows Firewall is off for the kind of network the computer is connected
  to now, and no other maker's firewall is on. "changed" if it was on at the last check. The other
  kinds show on or off, with no finding. If the kind of network could not be read, every kind
  that is off counts.
* ``share_new`` / ``share_unchecked``: a folder shared since the last check, or one whose
  permissions could not be read.

A part that could not be read is not "nothing there". Its findings stay as they were (their last
seen time does not move, so they still go after ``KEEP_DAYS``), and the next check compares with the
last check that did read it (``baseline``). A program whose publisher could not be read keeps the
finding it had.
"""

import hashlib
from datetime import datetime, timedelta
from typing import get_args

from aios_backend.apps.network_security.schemas import (
    FindingKind,
    FindingOut,
    Label,
    ProgramOut,
    SnapshotOut,
)
from aios_common.platforms.network import FirewallKind, Part

KINDS: tuple[FirewallKind, ...] = get_args(FirewallKind)

KEEP_DAYS = 14
# Ports used to reach a computer from outside: FTP, SSH, Telnet, file sharing (NetBIOS, SMB),
# Remote Desktop, VNC, remote PowerShell.
REMOTE_ACCESS_PORTS = frozenset({21, 22, 23, 139, 445, 3389, 5900, 5985, 5986})
NO_PUBLISHER = frozenset({"none", "invalid"})
_ORDER: dict[Label, int] = {
    "new": 0,
    "changed": 1,
    "firewall_off": 2,
    "listening": 3,
    "unchecked": 4,
}


def finding_id(subject: str) -> str:
    return hashlib.sha256(subject.encode("utf-8")).hexdigest()[:16]


def sockets_read(snapshot: SnapshotOut) -> bool:
    """False if the connections and listening ports could not be read at all."""
    return not any(u.part == "connected" and u.item is None for u in snapshot.unchecked)


def baseline(
    snapshot: SnapshotOut,
    base: SnapshotOut | None,
    read_at: dict[Part, datetime],
    now: datetime,
) -> tuple[SnapshotOut, dict[Part, datetime]]:
    """What the next check compares with: this check, with each part that could not be read
    taken from the last check that read it. ``read_at``: when each part was last read."""
    out = snapshot.model_copy(deep=True)
    out.unchecked = []
    times = dict(read_at)
    if sockets_read(snapshot):
        times["connected"] = times["listening"] = now
    elif base is not None:
        out.connected, out.listening = base.connected, base.listening
    if snapshot.firewall is not None:
        times["firewall"] = now
        old = {p.kind: p.on for p in base.firewall.profiles} if base and base.firewall else {}
        for p in out.firewall.profiles if out.firewall else []:
            if p.on is None:  # this kind of network could not be read: the last reading stays
                p.on = old.get(p.kind)
    elif base is not None:
        out.firewall = base.firewall
    if snapshot.shares is not None:
        times["sharing"] = now
    elif base is not None:
        out.shares = base.shares
    return out, times


def forget_old(base: SnapshotOut, read_at: dict[Part, datetime], now: datetime) -> bool:
    """Empty the parts of ``base`` last read more than ``KEEP_DAYS`` ago. True if any was."""
    oldest = now - timedelta(days=KEEP_DAYS)
    old = {part for part, at in read_at.items() if at < oldest}
    if "connected" in old or "listening" in old:
        base.connected, base.listening = [], []
    if "firewall" in old:
        base.firewall = None
    if "sharing" in old:
        base.shares = None
    for part in old:
        del read_at[part]
    return bool(old)


def carry_first_seen(snapshot: SnapshotOut, previous: SnapshotOut | None, now: datetime) -> None:
    """When each program was first seen, carried from the last check while it is still seen.
    Older than ``KEEP_DAYS``: null ("14 days ago or more"), so no older date is kept."""
    before: dict[str, datetime | None] = {}
    if previous is not None:
        for p in [c.program for c in previous.connected] + [x.program for x in previous.listening]:
            before[p.key] = p.first_seen
    oldest = now - timedelta(days=KEEP_DAYS)
    for p in [c.program for c in snapshot.connected] + [x.program for x in snapshot.listening]:
        seen = before[p.key] if p.key in before else now
        p.first_seen = seen if seen is not None and seen >= oldest else None


def findings(
    snapshot: SnapshotOut, previous: SnapshotOut | None, before: list[FindingOut], now: datetime
) -> list[FindingOut]:
    kept = {f.id: f for f in before}
    out: list[FindingOut] = []

    def carry(*kinds: FindingKind) -> None:
        """A part that could not be read: its findings stay exactly as they were."""
        out.extend(f for f in before if f.kind in kinds)

    def as_before(subject: str, program: ProgramOut) -> ProgramOut:
        """A publisher that could not be read this time: the one the finding was made with."""
        old = kept.get(finding_id(subject))
        if program.publisher.status != "unknown" or old is None or old.program is None:
            return program
        return program.model_copy(update={"publisher": old.program.publisher})

    def add(
        subject: str, kind: FindingKind, fresh: Label, *, keep: bool = True, **facts: object
    ) -> None:
        fid = finding_id(subject)
        old = kept.get(fid)
        out.append(
            FindingOut.model_validate(
                {
                    "id": fid,
                    "kind": kind,
                    "label": old.label if old is not None and keep else fresh,
                    "first_seen": old.first_seen if old is not None else now,
                    "last_seen": now,
                    **facts,
                }
            )
        )

    # A program that names no publisher, connected since the last check.
    if not sockets_read(snapshot):
        carry("unsigned_program_connected", "listening_on_network")
    # A program whose publisher could not be read then was not checked then: it can still be new.
    was_connected = (
        {c.program.key for c in previous.connected if c.program.publisher.status != "unknown"}
        if previous
        else set()
    )
    for c in snapshot.connected:
        subject = f"connected:{c.program.key}"
        p = as_before(subject, c.program)
        if p.own or p.publisher.status not in NO_PUBLISHER:
            continue
        new = previous is None or p.key not in was_connected
        if new or finding_id(subject) in kept:
            add(subject, "unsigned_program_connected", "new", program=p, remotes=c.remotes)

    # Programs listening on the network, one finding per program.
    was_listening = (
        {x.program.key for x in previous.listening if x.scope == "network"} if previous else set()
    )
    ports: dict[str, tuple[ProgramOut, list[int]]] = {}
    for x in snapshot.listening:
        if x.scope != "network" or x.program.own:
            continue
        ports.setdefault(x.program.key, (x.program, []))[1].append(x.port)
    for key, (read, found) in ports.items():
        program = as_before(f"listening:{key}", read)
        flagged = any(port in REMOTE_ACCESS_PORTS for port in found)
        if not flagged and program.publisher.status not in NO_PUBLISHER:
            continue
        label: Label = "new" if previous is not None and key not in was_listening else "listening"
        add(
            f"listening:{key}",
            "listening_on_network",
            label,
            program=program,
            ports=sorted(found),
        )

    # Windows Firewall off for the kind of network connected now, with no other firewall on.
    fw = snapshot.firewall
    # The kinds that count: those connected now, or all if that could not be read.
    counted = set(KINDS if fw is None or fw.current is None else fw.current)
    if fw is None:
        carry("firewall_off")
    else:  # a kind of network that could not be read keeps its finding
        unread = {p.kind for p in fw.profiles if p.on is None} & counted
        out.extend(f for f in before if f.kind == "firewall_off" and f.firewall in unread)
    if fw is not None and not fw.others:
        was_on = (
            {p.kind for p in previous.firewall.profiles if p.on}
            if previous is not None and previous.firewall is not None
            else set()
        )
        for profile in fw.profiles:
            if profile.on is False and profile.kind in counted:
                fresh: Label = "changed" if profile.kind in was_on else "firewall_off"
                subject = f"firewall:{profile.kind}"
                # Switched off again after being on: "changed" again, not the old label.
                add(
                    subject,
                    "firewall_off",
                    fresh,
                    keep=fresh != "changed",
                    firewall=profile.kind,
                    others_unknown=fw.others is None,
                )

    # Shared folders: new since the last check, or permissions that could not be read.
    if snapshot.shares is None:
        carry("share_new", "share_unchecked")
    else:
        had = (
            {s.name.lower() for s in previous.shares}
            if previous is not None and previous.shares is not None
            else None
        )
        for share in snapshot.shares:
            # Each rule has its own subject, so a finding never comes back under the other rule.
            name = share.name.lower()
            shared_since = f"share_new:{name}"
            if (had is not None and name not in had) or finding_id(shared_since) in kept:
                add(shared_since, "share_new", "new", share=share)  # still new until it is gone
            elif share.share_access is None or share.file_access is None:
                add(f"share_unchecked:{name}", "share_unchecked", "unchecked", share=share)

    return sorted(out, key=lambda f: (_ORDER[f.label], f.first_seen))
