"""Network security version 2: what the logs the OS itself writes say, and administrator mode.

Version 1 reads what the computer shows right now. Version 2 also reads two logs the OS writes
(R2), once a person has approved administrator mode:

* failed sign-ins to this computer (F7);
* the activity log (Windows' Sysmon): which program connected to which address, and the site
  names it looked up (F6, F10), and which program made or deleted files in the person's Desktop,
  Documents and Pictures folders (F9), as counts with no file names.

Administrator mode is one approval for a few listed changes to the OS (``NetworkAdmin.turn_on``):
the OS does the logging, and the collector reads the logs as a standard user with no keys (R9).
Switching it off puts back only what AIOS changed and clears no log of the OS or the company (R7).

Like ``network``: nothing here goes online (R3), nothing read is logged (R4), and what could not be
read is ``None`` with a reason (R6), never "nothing there". No record of who opened a file, and no
account names: a failed sign-in keeps where it came from, never the name typed (R11). A file
change keeps which of the three folders it was in, never the file's name.
"""

import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from aios_common.platforms.known_patterns import PatternCheck
from aios_common.platforms.network import Place, Reason

# Connections the firewall blocked (F8) are not read: Windows' firewall log leaves out most
# closed-port attempts and loses its permissions on every restart, and auditing them in the
# Security log writes thousands of entries a day, pushing out older ones (R7).
Source = Literal["sign_ins", "activity_log"]
SOURCES: tuple[Source, ...] = ("sign_ins", "activity_log")
# What administrator mode found for each log when it was switched on.
# ``ready``: on, and readable by this person (a Sysmon the company runs is read as it is).
# ``not_available``: this version of the OS does not have it. ``failed``: could not be set up.
SourceState = Literal["ready", "not_available", "failed"]
# Why administrator mode could not be switched on or off.
AdminProblem = Literal[
    "declined",  # the approval was not given (the prompt was closed or said no)
    "not_this_os",  # a development computer: only Windows has it
    "failed",  # the OS refused, or the change could not be made
    "timeout",  # no answer in time
]

# The folders watched for bursts of file changes (F9), fixed when administrator mode is switched
# on: the person's own Desktop, Documents and Pictures, wherever the OS keeps them.
FolderKind = Literal["desktop", "documents", "pictures"]
FOLDERS: tuple[FolderKind, ...] = ("desktop", "documents", "pictures")
# Why no folder is watched although administrator mode is on: it was switched on before AIOS
# watched folders ("update": switching it off and on again adds them), the activity log is not
# read ("not_read"), or the organisation's own Sysmon runs, which AIOS reads and never changes
# ("company").
FoldersOff = Literal["update", "not_read", "company"]

# Enough for 15 minutes of a busy computer; more is cut and said (``more``).
MAX_EVENTS = 5_000
MAX_TEXT = 1024


@dataclass(frozen=True)
class FailedSignIn:
    at: datetime
    # How the sign-in was tried: 3 over the network (file sharing), 10 Remote Desktop, 8 a
    # network sign-in with the password in clear, 2/7/11 at this computer.
    logon_type: int
    source: str | None  # the address it came from; None: this computer or not given
    workstation: str | None  # the name the other computer gave itself; may be anything
    place: Place | None  # None: this computer
    unknown_account: bool  # the name typed is not an account here (a guess)
    # The log's own number for the entry: two sign-ins alike in every field still count twice.
    record: int | None = None


@dataclass(frozen=True)
class Contact:
    """A program connected to an address (the activity log, event 3)."""

    at: datetime
    program_path: str | None
    program_name: str
    address: str
    port: int
    place: Place


@dataclass(frozen=True)
class Lookup:
    """A program looked up a site's name (the activity log, event 22)."""

    at: datetime
    program_path: str | None
    program_name: str
    name: str
    addresses: tuple[str, ...]


@dataclass(frozen=True)
class FileChange:
    """A program made (or overwrote) or deleted a file in a watched folder (the activity log,
    events 11 and 26). Which file is never read past the script that reads the log."""

    at: datetime
    program_path: str | None
    program_name: str
    folder: FolderKind
    change: Literal["made", "deleted"]
    # The log's own number for the entry: two changes alike in every field still count twice.
    record: int | None = None


@dataclass(frozen=True)
class PatternMatch:
    """A connection or a lookup that a community rule matches (F10)."""

    at: datetime
    check: PatternCheck
    program_path: str | None
    program_name: str
    site: str | None = None  # the name looked up, or the names that gave the address
    address: str | None = None
    port: int | None = None


@dataclass(frozen=True)
class LogUnchecked:
    source: Source
    reason: Reason


@dataclass(frozen=True)
class LogReading:
    """New entries since ``cursors`` was last given. A log that could not be read is ``None``
    with its reason in ``unchecked``; ``more``: entries left out past ``MAX_EVENTS`` (read next
    time); ``lost``: logs that overwrote entries before AIOS read them."""

    sign_ins: tuple[FailedSignIn, ...] | None
    contacts: tuple[Contact, ...] | None
    lookups: tuple[Lookup, ...] | None
    cursors: dict[str, str] = field(default_factory=dict)
    unchecked: tuple[LogUnchecked, ...] = ()
    more: tuple[Source, ...] = ()
    lost: tuple[Source, ...] = ()
    # Made or deleted files in the watched folders; None: the activity log could not be read.
    file_changes: tuple[FileChange, ...] | None = None


@dataclass(frozen=True)
class AdminState:
    """What administrator mode changed, as its record says. ``on``: AIOS's changes are in
    place. ``sources``: what each log was found to be when it was switched on."""

    on: bool
    sources: Mapping[Source, SourceState]
    since: datetime | None = None
    # The folders watched for file changes, as found when it was switched on.
    folders: tuple[FolderKind, ...] = ()
    # Folders whose place could not be read when it was switched on: not watched.
    folders_unread: tuple[FolderKind, ...] = ()
    # Why no folder is watched at all, when that is not for want of reading their places.
    folders_off: FoldersOff | None = None


ADMIN_OFF = AdminState(False, {})


class AdminError(Exception):
    """``detail``: which step failed, as a code with no content (``shell_execute:5``,
    ``exit:1``), so the log says where it stopped."""

    def __init__(self, problem: AdminProblem, detail: str = "") -> None:
        super().__init__(problem)
        self.problem = problem
        self.detail = detail or problem


class NetworkLogs:
    """Reads the logs and switches administrator mode. This base has none of it: every log is
    "not this OS", and administrator mode cannot be switched on."""

    def state(self) -> AdminState:
        return ADMIN_OFF

    def turn_on(self, stop: threading.Event) -> AdminState:
        """Ask for the one approval and make the listed changes. Blocks until the person has
        answered the OS's prompt and the changes are made."""
        raise AdminError("not_this_os")

    def turn_off(self, stop: threading.Event) -> AdminState:
        """Put back only what AIOS changed. Needs the approval again."""
        raise AdminError("not_this_os")

    def known_patterns(
        self,
        contacts: Iterable[Contact],
        lookups: Iterable[Lookup],
        names: Callable[[Contact], Sequence[str]],
    ) -> list[PatternMatch]:
        """The connections and lookups the community rules match (F10). ``names``: the site
        names the same program looked up that gave a contact's address."""
        return []

    def read(self, cursors: Mapping[str, str], stop: threading.Event) -> LogReading:
        return LogReading(
            None,
            None,
            None,
            dict(cursors),
            tuple(LogUnchecked(s, "not_this_os") for s in SOURCES),
        )
