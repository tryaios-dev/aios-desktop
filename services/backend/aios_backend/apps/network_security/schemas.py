"""Bodies for Network security (UI types in apps/ui/src/lib/types.ts, ``Network*``).

The backend sends what was read and which rule made each finding, as codes and data. The UI
writes every sentence (features/network-security/words.ts), so wording lives in one place and
nothing here reads like content. The same models are what the encrypted file keeps.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from aios_common.platforms.known_patterns import PatternGroup
from aios_common.platforms.network import (
    FirewallKind,
    Part,
    Place,
    PublisherStatus,
    Reason,
    Rights,
    Scope,
)
from aios_common.platforms.network_logs import (
    AdminProblem,
    FolderKind,
    FoldersOff,
    Source,
    SourceState,
)

FindingKind = Literal[
    "unsigned_program_connected",  # a program that names no publisher, connected since the last check
    "listening_on_network",  # remote access, or a program that names no publisher, listening
    "firewall_off",  # Windows Firewall off for a kind of network, and no other firewall on
    "share_new",  # a folder shared since the last check
    "share_unchecked",  # a shared folder whose permissions could not be read
    # Version 2, from the logs Windows writes (administrator mode):
    "failed_sign_ins",  # a burst of failed sign-ins to this computer from one place (F7)
    "folder_burst",  # one program made or deleted many files in the watched folders at once (F9)
    "known_pattern",  # a connection or a lookup a community rule matches (F10)
]
# How the finding is marked. "new": not there at the last check. "changed": was different.
Label = Literal["new", "changed", "listening", "firewall_off", "unchecked"]


class PublisherOut(BaseModel):
    status: PublisherStatus
    name: str | None = None


class ProgramOut(BaseModel):
    key: str
    name: str
    path: str | None  # null: could not be read
    services: list[str] = []
    publisher: PublisherOut
    own: bool = False
    # When a check first saw it connected or listening, kept while it stays; at most 14 days ago.
    first_seen: datetime | None = None


class RemoteOut(BaseModel):
    address: str
    port: int
    place: Place


class ConnectedOut(BaseModel):
    program: ProgramOut
    remotes: list[RemoteOut]
    more_remotes: int = 0


class ListeningOut(BaseModel):
    program: ProgramOut
    port: int
    scope: Scope


class FirewallProfileOut(BaseModel):
    kind: FirewallKind
    on: bool | None


class FirewallOut(BaseModel):
    profiles: list[FirewallProfileOut]
    others: list[str] | None  # other makers' firewalls that are on; null: could not be read
    # The kinds of network connected now; null: could not be read (or kept before it was read).
    current: list[FirewallKind] | None = None


class AccessOut(BaseModel):
    who: str
    sid: str
    rights: Rights


class ShareOut(BaseModel):
    name: str
    path: str | None
    share_access: list[AccessOut] | None
    file_access: list[AccessOut] | None


class UncheckedOut(BaseModel):
    part: Part
    reason: Reason
    item: str | None = None


class SnapshotOut(BaseModel):
    """Everything the last finished check read, whether or not it led to a finding."""

    checked_at: datetime
    connected: list[ConnectedOut]
    listening: list[ListeningOut]
    firewall: FirewallOut | None
    shares: list[ShareOut] | None
    unchecked: list[UncheckedOut]


class BurstOut(BaseModel):
    """What a finding from the logs is about: the busiest stretch seen from one place."""

    source: str | None  # the address it came from; null: not given
    place: Place | None  # null: this computer
    # The name the other computer gave itself (failed sign-ins only): may be anything.
    workstation: str | None = None
    count: int
    started_at: datetime
    ended_at: datetime
    minutes: int  # how long the stretch lasted, rounded up
    # How the sign-ins were tried: 3 file sharing, 8 clear-text, 10 Remote
    # Desktop.
    logon_types: list[int] = []
    unknown_accounts: int = 0  # of ``count``, names that are not an account here


class FileBurstOut(BaseModel):
    """What a folder_burst finding is about: the busiest stretch of one program's file changes
    in the watched folders. Counts and folders only, never a file's name (R11)."""

    program_name: str
    program_path: str | None
    folders: list[FolderKind]
    made: int  # made or overwritten
    deleted: int
    count: int
    started_at: datetime
    ended_at: datetime
    minutes: int


class PatternOut(BaseModel):
    """What a known_pattern finding is about: the community rule, and what it matched first.
    ``author`` is shown with it (the rules' licence, DRL 1.1)."""

    rule_id: str
    title: str
    author: str
    url: str
    level: str | None = None
    group: PatternGroup
    program_name: str
    program_path: str | None
    site: str | None = None  # the name looked up, or the names that gave the address
    address: str | None = None
    port: int | None = None
    count: int = 1  # times matched while the finding is kept


class FindingOut(BaseModel):
    id: str
    kind: FindingKind
    label: Label
    first_seen: datetime
    last_seen: datetime
    # What it is about; which fields are set depends on ``kind``.
    program: ProgramOut | None = None
    remotes: list[RemoteOut] = []
    ports: list[int] = []
    firewall: FirewallKind | None = None
    # Whether another maker's firewall could be read (firewall_off): if not, it is not certain.
    others_unknown: bool = False
    share: ShareOut | None = None
    burst: BurstOut | None = None  # failed_sign_ins
    file_burst: FileBurstOut | None = None  # folder_burst
    pattern: PatternOut | None = None  # known_pattern


class ExplanationOut(BaseModel):
    finding_id: str
    text: str
    model_id: str
    made_at: datetime


class RecheckOut(BaseModel):
    """The result of "Check again" on one finding."""

    finding_id: str
    result: Literal["still", "gone", "failed"]
    at: datetime


class RunningOut(BaseModel):
    started_at: datetime
    part: Part
    parts: list[Part]
    finding_id: str | None = None  # "Check again" on this finding


class ExplainingOut(BaseModel):
    finding_id: str
    text: str  # so far


class AdminOut(BaseModel):
    """Administrator mode (version 2): one approval for a few listed Windows changes."""

    on: bool
    since: datetime | None = None
    # What each log was found to be when it was switched on.
    sources: dict[Source, SourceState] = {}
    # Being switched on or off now: Windows' prompt is open, or the changes are being made.
    busy: Literal["on", "off"] | None = None
    problem: AdminProblem | None = None  # why the last switch did not happen
    # The folders watched for bursts of file changes, as found when it was switched on.
    folders: list[FolderKind] = []
    # Folders whose place could not be read when it was switched on: not watched.
    folders_unread: list[FolderKind] = []
    # Why no folder is watched at all (switched on before this version, the activity log is not
    # read, or the organisation's own Sysmon runs).
    folders_off: FoldersOff | None = None


class AdminIn(BaseModel):
    on: bool


class DestinationOut(BaseModel):
    """Where one program connected, over the last 14 days (F6)."""

    address: str
    port: int
    place: Place
    names: list[str] = []  # the site names the program looked up that gave this address
    first_seen: datetime
    last_seen: datetime
    days: dict[str, int] = {}  # times seen on each day ("2026-12-11"), at most the last 14
    night: int = 0  # of those, between midnight and 6 in the morning, this computer's time


class ProgramHistoryOut(BaseModel):
    key: str
    name: str
    path: str | None
    destinations: list[DestinationOut]
    more_destinations: int = 0


class HistoryOut(BaseModel):
    programs: list[ProgramHistoryOut]
    # Where it came from: the checks every 15 minutes always; the activity log once
    # administrator mode is on (then also connections between checks, and site names).
    activity_log: bool
    keep_days: int


class NetworkStateOut(BaseModel):
    added: bool
    on: bool
    running: RunningOut | None
    last_check: SnapshotOut | None
    findings: list[FindingOut]
    explanations: list[ExplanationOut]
    explaining: ExplainingOut | None
    # Something new or changed since the screen was last opened (the dot in the menu).
    unseen: bool
    # The last check did not finish; what is shown is from ``last_check``.
    failed_at: datetime | None
    recheck: RecheckOut | None
    interval_s: int
    keep_days: int
    admin: AdminOut


class CheckIn(BaseModel):
    """``finding_id``: "Check again" on that finding (a whole check, then its result)."""

    finding_id: str | None = Field(default=None, min_length=1, max_length=64)


class Kept(BaseModel):
    """What the encrypted file holds."""

    version: int = 1
    snapshot: SnapshotOut | None = None
    findings: list[FindingOut] = []
    explanations: list[ExplanationOut] = []
    unseen: bool = False
    failed_at: datetime | None = None
    # What the next check compares with: each part as the last check that read it saw it, and
    # when that was (rules.baseline). None in a file from before: the last check is used.
    baseline: SnapshotOut | None = None
    read_at: dict[Part, datetime] = {}
    # Version 2. Where each log was read up to (a record number), the last minutes of failed
    # sign-ins (a burst across two checks is still one burst), and each program's history.
    cursors: dict[str, str] = {}
    recent: "Recent" = Field(default_factory=lambda: Recent())
    history: list[ProgramHistoryOut] = []
    admin_problem: AdminProblem | None = None


class SignInEvent(BaseModel):
    at: datetime
    logon_type: int
    source: str | None
    workstation: str | None
    place: Place | None
    unknown_account: bool
    record: int | None = None  # the log's number for the entry


class FileChangeEvent(BaseModel):
    at: datetime
    program_path: str | None
    program_name: str
    folder: FolderKind
    change: Literal["made", "deleted"]
    record: int | None = None  # the log's number for the entry


class Recent(BaseModel):
    sign_ins: list[SignInEvent] = []
    file_changes: list[FileChangeEvent] = []


Kept.model_rebuild()
