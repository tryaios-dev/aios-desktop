"""Network security (design brief F1-F5, R1-R8; ADR 0018).

Rules make the findings from what a check read and the check before; the AI only explains. Off
by default and off stops at once (R1). What is kept is encrypted, deleted after 14 days, on
request or with the skill, and never in backups (R7). The activity record notes switching and
deleting, never a finding (NS3). The Windows reading itself is checked on a Windows computer;
here a fake reader stands in, and the parser of Windows' answer is tested on its own.
"""

import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers
from tests.test_backup import choose
from tests.test_setup import first_run

from aios_backend.apps.network_security import rules
from aios_backend.apps.network_security.repository import FILE_NAME, Store
from aios_backend.apps.network_security.schemas import Kept, SnapshotOut
from aios_backend.apps.network_security.service import KEEP_DAYS, facts, snapshot_of
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_common.platforms.network import (
    Connected,
    Firewall,
    FirewallProfile,
    Listening,
    NetworkReader,
    Part,
    Program,
    Publisher,
    Reading,
    Remote,
    Share,
    Stopped,
    Unchecked,
    place_of,
    scope_of,
)
from aios_common.platforms.windows_network import SCRIPT_PATH, parse, run_powershell
from db.session import Database

NOW = datetime(2026, 12, 4, 9, 40, tzinfo=UTC)
MS = Publisher("named", "Microsoft Windows")
BROWSER = Program(
    "c:\\program files\\browser\\browser.exe",
    "browser.exe",
    "C:\\Program Files\\Browser\\browser.exe",
    publisher=Publisher("named", "Browser Ltd"),
)
UPDATER = Program(
    "c:\\users\\sam\\appdata\\local\\updater.exe",
    "updater.exe",
    "C:\\Users\\Sam\\AppData\\Local\\updater.exe",
    publisher=Publisher("none"),
)
HIDDEN = Program("name:hidden.exe", "hidden.exe", None)  # its file and publisher could not be read
SYSTEM = Program("name:system", "System", None)
RPC = Program(
    "c:\\windows\\system32\\svchost.exe|rpc",
    "svchost.exe",
    "C:\\Windows\\System32\\svchost.exe",
    ("Remote Procedure Call (RPC)",),
    MS,
)
AIOS = Program("aios", "AIOS", None, own=True)
WEB = Remote("203.0.113.7", 443, "internet")
ON = Firewall(tuple(FirewallProfile(k, True) for k in ("domain", "private", "public")), ())
CLIENTS = Share("Clients", "D:\\Shared\\Clients", None, ())


def reading(
    connected: tuple[Connected, ...] = (Connected(BROWSER, (WEB,)),),
    listening: tuple[Listening, ...] = (
        Listening(RPC, 135, "network"),
        Listening(AIOS, 47321, "this_computer"),
    ),
    firewall: Firewall | None = ON,
    shares: tuple[Share, ...] | None = (),
) -> Reading:
    return Reading(connected, listening, firewall, shares)


def check(read: Reading, previous: Kept | None = None, at: datetime = NOW) -> Kept:
    """One check after ``previous``, as the service makes it."""
    kept = previous.model_copy(deep=True) if previous else Kept()
    snapshot = snapshot_of(read, at)
    base = kept.baseline if kept.baseline is not None else kept.snapshot
    rules.carry_first_seen(snapshot, base, at)
    kept.findings = rules.findings(snapshot, base, kept.findings, at)
    kept.baseline, kept.read_at = rules.baseline(snapshot, base, kept.read_at, at)
    kept.snapshot = snapshot
    return kept


def kinds(kept: Kept) -> list[tuple[str, str]]:
    return [(f.kind, f.label) for f in kept.findings]


# ------------------------------------------------------------------ rules
def test_an_ordinary_computer_has_nothing_to_report() -> None:
    """Windows' own programs listening, a signed browser connected, the firewall on: no finding.
    AIOS itself is listed as one program on this computer only, and never a finding."""
    kept = check(reading())
    assert kept.findings == []
    assert [x.program.name for x in kept.snapshot.listening] == ["svchost.exe", "AIOS"]


def test_a_program_with_no_publisher_is_new_only_since_the_last_check() -> None:
    # The first check flags one already connected: it may have been running before the skill.
    first = check(reading(connected=(Connected(UPDATER, (WEB,)),)))
    assert kinds(first) == [("unsigned_program_connected", "new")]
    assert kinds(check(reading(connected=(Connected(UPDATER, (WEB,)),)), first)) == kinds(first)
    second = check(reading(), first)
    assert second.findings == []
    third = check(
        reading(connected=(Connected(BROWSER, (WEB,)), Connected(UPDATER, (WEB,)))), second
    )
    assert kinds(third) == [("unsigned_program_connected", "new")]
    finding = third.findings[0]
    assert finding.program.name == "updater.exe" and finding.remotes[0].address == "203.0.113.7"
    # It stays, with its label and when it was first seen, while it is still connected (NS12).
    later = NOW + timedelta(minutes=15)
    fourth = check(reading(connected=(Connected(UPDATER, (WEB,)),)), third, later)
    assert kinds(fourth) == [("unsigned_program_connected", "new")]
    assert fourth.findings[0].first_seen == NOW and fourth.findings[0].last_seen == later
    assert check(reading(), fourth).findings == []  # gone once it is no longer seen


def test_a_publisher_that_could_not_be_read_is_not_a_finding() -> None:
    """Not knowing is not a finding: it shows as "could not check" in What AIOS saw."""
    first = check(reading(connected=()))
    second = check(reading(connected=(Connected(HIDDEN, (WEB,)),)), first)
    assert second.findings == []
    assert second.snapshot.connected[0].program.publisher.status == "unknown"
    # A program first seen when its publisher could not be read, then read as naming none:
    # flagged then, since it was never checked before.
    unread = check(reading(connected=(Connected(UNREAD_UPDATER, (WEB,)),)), first)
    assert unread.findings == []
    read = check(reading(connected=(Connected(UPDATER, (WEB,)),)), unread)
    assert kinds(read) == [("unsigned_program_connected", "new")]


def test_remote_access_and_unsigned_programs_listening_on_the_network() -> None:
    read = reading(
        listening=(
            Listening(SYSTEM, 445, "network"),
            Listening(SYSTEM, 139, "network"),
            Listening(RPC, 135, "network"),
            Listening(UPDATER, 8080, "network"),
            Listening(UPDATER, 9000, "this_computer"),
            Listening(BROWSER, 9222, "this_computer"),
        )
    )
    kept = check(read)
    assert kinds(kept) == [("listening_on_network", "listening")] * 2
    assert {f.program.name: f.ports for f in kept.findings} == {
        "System": [139, 445],
        "updater.exe": [8080],
    }
    # Listening since the last check: New.
    newer = check(reading(listening=(*read.listening, Listening(BROWSER, 3389, "network"))), kept)
    labels = {f.program.name: f.label for f in newer.findings}
    assert labels == {"System": "listening", "updater.exe": "listening", "browser.exe": "new"}


def test_firewall_off_and_switched_off_since_the_last_check() -> None:
    off = Firewall(
        (
            FirewallProfile("domain", True),
            FirewallProfile("private", True),
            FirewallProfile("public", False),
        ),
        (),
    )
    assert kinds(check(reading(firewall=off))) == [("firewall_off", "firewall_off")]
    changed = check(reading(firewall=off), check(reading()))
    assert kinds(changed) == [("firewall_off", "changed")]
    assert changed.findings[0].firewall == "public"
    # Another maker's firewall is on: Windows Firewall is off by design, nothing to report.
    assert check(reading(firewall=replace(off, others=("Other Firewall",)))).findings == []
    # Whether another firewall is on could not be read: a finding, marked not certain.
    unsure = check(reading(firewall=replace(off, others=None)))
    assert unsure.findings[0].others_unknown is True


def test_firewall_off_counts_only_for_the_kind_of_network_connected_now() -> None:
    public_off = Firewall(
        (
            FirewallProfile("domain", True),
            FirewallProfile("private", True),
            FirewallProfile("public", False),
        ),
        (),
    )
    at_home = replace(public_off, current=("private",))
    first = check(reading(firewall=at_home))
    assert first.findings == []  # public is off, but this is a private network
    assert first.snapshot is not None and first.snapshot.firewall is not None
    assert [p.on for p in first.snapshot.firewall.profiles] == [True, True, False]  # still shown
    # Connected to a public network (a café): now it counts.
    cafe = check(reading(firewall=replace(public_off, current=("private", "public"))), first)
    assert kinds(cafe) == [("firewall_off", "firewall_off")]
    assert cafe.findings[0].firewall == "public"
    # Back home: the finding goes. Offline: nothing counts.
    assert check(reading(firewall=at_home), cafe).findings == []
    assert check(reading(firewall=replace(public_off, current=())), cafe).findings == []
    # A kind that could not be read keeps its finding only while connected to it.
    unread = replace(
        public_off, profiles=(*public_off.profiles[:2], FirewallProfile("public", None))
    )
    assert check(reading(firewall=replace(unread, current=("private",))), cafe).findings == []


def test_shared_folders() -> None:
    readable = Share("Photos", "D:\\Photos", (), ())
    first = check(reading(shares=(CLIENTS, readable)))
    assert kinds(first) == [("share_unchecked", "unchecked")]  # who can open it: not read
    added = Share("Projects", "D:\\Projects", (), ())
    second = check(reading(shares=(CLIENTS, readable, added)), first)
    assert sorted(kinds(second)) == [("share_new", "new"), ("share_unchecked", "unchecked")]
    assert check(reading(shares=(CLIENTS, readable)), second).findings[0].share.name == "Clients"


def test_a_share_read_at_last_is_not_kept_under_the_other_rule() -> None:
    """Permissions not read, then read: the "could not check" finding goes, and nothing stays."""
    first = check(reading(shares=(CLIENTS,)))
    assert kinds(first) == [("share_unchecked", "unchecked")]
    readable = replace(CLIENTS, share_access=(), file_access=())
    second = check(reading(shares=(readable,)), first)
    assert kinds(second) == []
    assert kinds(check(reading(shares=(readable,)), second)) == []
    # A new share whose permissions are later read stays "new" until it is no longer shared.
    added = Share("Projects", "D:\\Projects", None, None)
    third = check(reading(shares=(readable, added)), second)
    assert kinds(third) == [("share_new", "new")]
    fourth = check(reading(shares=(readable, replace(added, share_access=()))), third)
    assert kinds(fourth) == [("share_new", "new")]
    assert kinds(check(reading(shares=(readable,)), fourth)) == []


PUBLIC_OFF = Firewall(
    (
        FirewallProfile("domain", True),
        FirewallProfile("private", True),
        FirewallProfile("public", False),
    ),
    (),
)
UNREAD_UPDATER = replace(UPDATER, publisher=Publisher("unknown"))


def test_a_part_that_could_not_be_read_keeps_its_findings_and_its_comparison() -> None:
    """PowerShell timed out at one check: publishers, firewall and shares were not read. The
    findings stay as they were, and the next check still compares with what was last read."""
    start = check(reading())
    seen = reading(
        connected=(Connected(BROWSER, (WEB,)), Connected(UPDATER, (WEB,))),
        firewall=PUBLIC_OFF,
        shares=(Share("Projects", "D:\\Projects", (), ()),),
    )
    first = check(seen, start, NOW + timedelta(minutes=15))
    expected = [
        ("unsigned_program_connected", "new"),
        ("share_new", "new"),
        ("firewall_off", "changed"),
    ]
    assert sorted(kinds(first)) == sorted(expected)

    timed_out = reading(
        connected=(Connected(BROWSER, (WEB,)), Connected(UNREAD_UPDATER, (WEB,))),
        firewall=None,
        shares=None,
    )
    second = check(timed_out, first, NOW + timedelta(minutes=30))
    assert sorted(kinds(second)) == sorted(expected)
    by_kind = {f.kind: f for f in second.findings}
    assert by_kind["firewall_off"].last_seen == NOW + timedelta(minutes=15)  # not seen again
    assert by_kind["unsigned_program_connected"].program.publisher.status == "none"

    # Read again: nothing comes back as new, and a folder shared meanwhile is spotted.
    later = replace(seen, shares=(*seen.shares, Share("Extra", "D:\\Extra", (), ())))
    third = check(later, second, NOW + timedelta(minutes=45))
    assert sorted(kinds(third)) == sorted([*expected, ("share_new", "new")])
    assert {f.share.name for f in third.findings if f.share} == {"Projects", "Extra"}


def test_connections_that_could_not_be_read_keep_their_findings() -> None:
    first = check(reading())
    with_updater = reading(connected=(Connected(BROWSER, (WEB,)), Connected(UPDATER, (WEB,))))
    second = check(with_updater, first)
    denied = replace(
        reading(connected=(), listening=()),
        unchecked=(
            Unchecked("connected", "access_denied"),
            Unchecked("listening", "access_denied"),
        ),
    )
    third = check(denied, second)
    assert kinds(third) == [("unsigned_program_connected", "new")]
    fourth = check(with_updater, third)
    assert kinds(fourth) == [("unsigned_program_connected", "new")]
    assert not check(reading(), fourth).findings  # gone once it is no longer connected


def test_a_kind_of_network_that_could_not_be_read_keeps_its_firewall_finding() -> None:
    first = check(reading(firewall=PUBLIC_OFF))
    unread = replace(
        PUBLIC_OFF, profiles=(*PUBLIC_OFF.profiles[:2], FirewallProfile("public", None))
    )
    second = check(reading(firewall=unread), first)
    assert kinds(second) == [("firewall_off", "firewall_off")]
    # Read as on, then off again: "changed", compared with the last reading of it.
    on = check(reading(), second)
    assert kinds(check(reading(firewall=PUBLIC_OFF), on)) == [("firewall_off", "changed")]


def test_what_a_part_last_read_is_forgotten_after_fourteen_days() -> None:
    first = check(reading(shares=(Share("Projects", "D:\\Projects", (), ()),)))
    assert first.baseline is not None and first.baseline.shares
    later = NOW + timedelta(days=KEEP_DAYS + 1)
    assert rules.forget_old(first.baseline, first.read_at, later)
    assert first.baseline.shares is None and first.baseline.firewall is None
    assert first.read_at == {}


def test_first_seen_is_kept_no_longer_than_fourteen_days() -> None:
    first = check(reading())
    assert first.snapshot.connected[0].program.first_seen == NOW
    later = NOW + timedelta(days=KEEP_DAYS + 1)
    assert check(reading(), first, later).snapshot.connected[0].program.first_seen is None


def test_places_and_scopes() -> None:
    assert place_of("203.0.113.7") == "internet"
    assert place_of("2001:db8::1") == "internet"
    assert place_of("100.64.0.1") == "internet"  # the internet provider's shared range
    assert place_of("192.168.1.20") == "local_network"
    assert place_of("fe80::1%12") == "local_network"
    assert place_of("::ffff:10.0.0.2") == "local_network"
    assert place_of("127.0.0.1") is None and place_of("::1") is None  # left out (NS9)
    assert scope_of("127.0.0.1") == "this_computer" and scope_of("::1") == "this_computer"
    assert scope_of("0.0.0.0") == "network" and scope_of("::") == "network"  # noqa: S104
    assert scope_of("192.168.1.20") == "network"


def test_the_windows_script_ships_as_a_plain_file() -> None:
    """Run with -File (not an encoded command), so it must be in the build; Windows PowerShell
    5.1 reads a file without a byte order mark as the local code page, so it stays ASCII."""
    SCRIPT_PATH.read_bytes().decode("ascii")
    spec = Path(__file__).resolve().parents[3] / "build" / "pyinstaller" / "backend.spec"
    assert '"platforms/*.ps1"' in spec.read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="runs Windows PowerShell")
def test_the_windows_script_reads_publishers_firewall_and_shares() -> None:
    """The real script on the CI runner: every path sent comes back with its publisher."""
    system32 = Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32"
    paths = [str(system32 / "notepad.exe"), str(system32 / "svchost.exe")]
    raw, _ = run_powershell(json.dumps(paths), threading.Event())
    assert raw is not None
    extras = parse(raw)
    assert set(extras.publishers) == set(paths)
    assert all(p.status == "named" and p.name for p in extras.publishers.values()), raw
    assert extras.firewall is not None and extras.firewall.current is not None, raw
    assert extras.shares is not None


def test_the_model_gets_the_facts_as_data_without_keys() -> None:
    first = check(reading(connected=()))
    kept = check(reading(connected=(Connected(UPDATER, (WEB,) * 1),)), first)
    finding = kept.findings[0]
    assert finding.program is not None and finding.program.first_seen is not None
    data = json.loads(facts(finding))
    assert data["kind"] == "unsigned_program_connected"
    assert data["program"]["name"] == "updater.exe" and "key" not in data["program"]
    assert "id" not in data
    assert "first_seen" not in data and "last_seen" not in data
    assert "first_seen" not in data["program"]  # no time anywhere, the program's included


# ------------------------------------------------------------------ Windows' answer
def test_windows_answer_is_read_by_sid_and_anything_odd_counts_as_not_read() -> None:
    out = parse(
        {
            "signatures": [
                {"path": "C:\\a.exe", "status": "Valid", "signer": "Maker Ltd"},
                {"path": "C:\\b.exe", "status": "NotSigned", "signer": None},
                {"path": "C:\\c.exe", "status": "HashMismatch", "signer": "Maker Ltd"},
                {"path": "C:\\d.exe", "status": "Valid", "signer": None},
                {"path": "C:\\e.exe", "status": "UnknownError"},
            ],
            "firewall": [
                {"name": "Domain", "enabled": "True"},
                {"name": "Private", "enabled": "True"},
                {"name": "Public", "enabled": "False"},
            ],
            "others": [],
            "networks": "Private",  # a list of one, as the item itself
            # PowerShell writes a list of one as the item itself.
            "shares": {
                "name": "Clients",
                "path": "D:\\Shared\\Clients",
                "share_error": "access_denied",
                "files": [
                    {"who": "Jeder", "sid": "S-1-1-0", "rights": 1179817},
                    {"who": "BUILTIN\\Administratoren", "sid": "S-1-5-32-544", "rights": 2032127},
                    # Generic read and write.
                    {"who": "Sam", "sid": "S-1-5-21-1", "rights": -1073741824},
                ],
            },
        }
    )
    assert {p: x.status for p, x in out.publishers.items()} == {
        "C:\\a.exe": "named",
        "C:\\b.exe": "none",
        "C:\\c.exe": "invalid",
        "C:\\d.exe": "unknown",  # valid, but no name to show: not a named publisher
        "C:\\e.exe": "unknown",
    }
    assert out.firewall is not None and out.firewall.others == ()
    assert out.firewall.current == ("private",)
    assert [(p.kind, p.on) for p in out.firewall.profiles] == [
        ("domain", True),
        ("private", True),
        ("public", False),
    ]
    assert out.shares is not None and len(out.shares) == 1
    share = out.shares[0]
    assert share.share_access is None  # Windows shows it to an administrator only
    assert [(a.sid, a.rights) for a in share.file_access or ()] == [
        ("S-1-1-0", "read"),
        ("S-1-5-32-544", "full"),
        ("S-1-5-21-1", "change"),
    ]
    assert [(u.part, u.reason, u.item) for u in out.unchecked] == [
        ("sharing", "needs_administrator", "Clients")
    ]


def test_windows_answer_with_parts_that_failed() -> None:
    out = parse({"signatures": [], "firewall_error": "failed", "shares_error": "access_denied"})
    assert out.firewall is None and out.shares is None
    # Which network is connected could not be read: every kind that is off counts.
    firewall = parse({"firewall": [{"name": "Public", "enabled": "False"}], "networks_error": "x"})
    assert firewall.firewall is not None and firewall.firewall.current is None
    offline = parse({"firewall": [], "networks": []}).firewall
    assert offline is not None and offline.current == ()
    assert [(u.part, u.reason) for u in out.unchecked] == [
        ("firewall", "failed"),
        ("sharing", "access_denied"),
    ]


# ------------------------------------------------------------------ the skill, end to end
class FakeReader(NetworkReader):
    """Reads ``self.reading``. ``hold`` keeps a check under way until it is set or stopped."""

    def __init__(self) -> None:
        super().__init__()
        self.reading = reading()
        self.hold: threading.Event | None = None
        self.fail = False
        self.reads = 0

    def read(self, on_part: Callable[[Part], None], stop: threading.Event) -> Reading:
        self.reads += 1
        on_part("connected")
        if self.hold is not None:
            while not self.hold.is_set():
                if stop.wait(0.01):
                    raise Stopped
        if self.fail:
            raise OSError("unreadable")
        return self.reading


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def app_client(
    settings: Settings, db: Database, reader: FakeReader, answers: FakeAnswers
) -> Iterator[TestClient]:
    app = create_app(settings, db, answers, network_reader=lambda: reader)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        yield c


def settled(client: TestClient, until: Callable[[dict], bool] | None = None) -> dict:
    """The state once no check (and no explanation) is under way, or ``until`` holds."""
    deadline = time.monotonic() + 5
    while True:
        state: dict = client.get("/network-security").json()
        done = until(state) if until else state["running"] is None and state["explaining"] is None
        if done:
            return state
        assert time.monotonic() < deadline, state
        time.sleep(0.02)


def kept_file(settings: Settings) -> Path:
    return settings.chats_db.parent / FILE_NAME


def test_off_until_added_then_checks_at_once(app_client: TestClient, reader: FakeReader) -> None:
    state = app_client.get("/network-security").json()
    assert (state["added"], state["on"], state["last_check"]) == (False, False, None)
    assert app_client.post("/network-security/check", json={}).json() == {
        "error": "skill_not_added"
    }
    assert reader.reads == 0  # R1: nothing is read until the skill is added

    entry = next(
        s for s in app_client.get("/skills").json()["catalogue"] if s["id"] == "network-security"
    )
    assert (entry["bundled"], entry["page"], entry["size_bytes"]) == (True, "/network-security", 0)
    assert entry["category"] == "Security" and len(entry["never"]) == 3

    assert app_client.post("/skills/network-security").status_code == 200
    state = settled(app_client, lambda s: s["last_check"] is not None)
    assert state["on"] and state["findings"] == [] and state["interval_s"] == 15 * 60
    assert [p["program"]["name"] for p in state["last_check"]["connected"]] == ["browser.exe"]


def test_a_new_finding_is_marked_until_the_screen_is_opened(
    app_client: TestClient, reader: FakeReader
) -> None:
    app_client.post("/skills/network-security")
    settled(app_client, lambda s: s["last_check"] is not None)
    reader.reading = reading(connected=(Connected(UPDATER, (WEB,)),))
    app_client.post("/network-security/check", json={})
    state = settled(app_client, lambda s: s["running"] is None and bool(s["findings"]))
    assert [(f["kind"], f["label"]) for f in state["findings"]] == [
        ("unsigned_program_connected", "new")
    ]
    assert state["unseen"] is True
    assert app_client.post("/network-security/seen").status_code == 204
    assert app_client.get("/network-security").json()["unseen"] is False


def test_check_again_says_whether_the_finding_is_still_seen(
    app_client: TestClient, reader: FakeReader
) -> None:
    reader.reading = reading(firewall=replace(ON, profiles=(FirewallProfile("public", False),)))
    app_client.post("/skills/network-security")
    state = settled(app_client, lambda s: bool(s["findings"]))
    fid = state["findings"][0]["id"]
    app_client.post("/network-security/check", json={"finding_id": fid})
    assert settled(app_client, lambda s: s["recheck"] is not None)["recheck"]["result"] == "still"
    reader.reading = reading()
    app_client.post("/network-security/check", json={"finding_id": fid})
    state = settled(app_client, lambda s: s["recheck"] is not None and s["running"] is None)
    assert state["recheck"]["result"] == "gone" and state["findings"] == []
    missing = app_client.post("/network-security/check", json={"finding_id": "0" * 16})
    assert missing.json() == {"error": "finding_not_found"}


def test_check_again_cannot_say_still_when_the_part_was_not_read(
    app_client: TestClient, reader: FakeReader
) -> None:
    reader.reading = reading(firewall=PUBLIC_OFF)
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    reader.reading = reading(firewall=None)
    app_client.post("/network-security/check", json={"finding_id": fid})
    state = settled(app_client, lambda s: s["recheck"] is not None and s["running"] is None)
    assert state["recheck"]["result"] == "failed" and state["findings"][0]["id"] == fid


def test_a_check_that_fails_keeps_the_last_one(app_client: TestClient, reader: FakeReader) -> None:
    app_client.post("/skills/network-security")
    first = settled(app_client, lambda s: s["last_check"] is not None)["last_check"]
    reader.fail = True
    app_client.post("/network-security/check", json={})
    state = settled(app_client, lambda s: s["failed_at"] is not None)
    assert state["last_check"] == first


def test_switching_off_stops_a_check_at_once_and_keeps_nothing_from_it(
    app_client: TestClient, reader: FakeReader
) -> None:
    reader.hold = threading.Event()
    app_client.post("/skills/network-security")
    settled(app_client, lambda s: s["running"] is not None)
    app_client.put("/skills/network-security/enabled", json={"enabled": False})
    state = settled(app_client, lambda s: s["running"] is None)
    reader.hold.set()
    time.sleep(0.1)
    state = app_client.get("/network-security").json()
    assert (state["on"], state["running"], state["last_check"]) == (False, None, None)
    assert app_client.post("/network-security/check", json={}).json() == {"error": "skill_off"}
    # Turning it on again checks at once (NS17).
    app_client.put("/skills/network-security/enabled", json={"enabled": True})
    assert settled(app_client, lambda s: s["last_check"] is not None)["on"] is True


def test_findings_are_encrypted_out_of_backups_and_go_with_the_skill(
    app_client: TestClient, reader: FakeReader, settings: Settings, tmp_path: Path
) -> None:
    first_run(app_client)
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    settled(app_client, lambda s: bool(s["findings"]))
    raw = kept_file(settings).read_bytes()
    assert b"Clients" not in raw and b"browser.exe" not in raw  # R7: encrypted

    usb = tmp_path / "usb"
    usb.mkdir()
    choose(app_client, usb)
    folder = Path(app_client.post("/backup").json()["path"])
    assert FILE_NAME not in {p.name for p in folder.iterdir()}  # R7: not in backups

    assert app_client.delete("/skills/network-security").status_code == 204
    state = app_client.get("/network-security").json()
    assert (state["added"], state["findings"], state["last_check"]) == (False, [], None)
    assert not kept_file(settings).exists()  # NS2: removing the skill deletes what it kept


def test_delete_findings_now(
    app_client: TestClient, reader: FakeReader, settings: Settings
) -> None:
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    settled(app_client, lambda s: bool(s["findings"]))
    reader.hold = threading.Event()  # the next check, due at once, does not finish meanwhile
    assert app_client.delete("/network-security/findings").status_code == 204
    state = app_client.get("/network-security").json()
    assert (state["findings"], state["last_check"]) == ([], None)
    reader.hold.set()


def test_activity_notes_switching_and_deleting_never_a_finding(
    app_client: TestClient, reader: FakeReader
) -> None:
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    settled(app_client, lambda s: bool(s["findings"]))
    app_client.put("/skills/network-security/enabled", json={"enabled": False})
    app_client.put("/skills/network-security/enabled", json={"enabled": False})  # no change
    app_client.put("/skills/network-security/enabled", json={"enabled": True})
    app_client.delete("/network-security/findings")
    events = [e for e in app_client.get("/evidence").json() if e["event_type"].startswith("skill_")]
    assert [e["event_type"] for e in events] == [
        "skill_installed",
        "skill_turned_off",
        "skill_turned_on",
        "skill_findings_deleted",
    ]
    assert all(e["payload"]["skill_id"] == "network-security" for e in events)
    assert "Clients" not in json.dumps(events) and "browser" not in json.dumps(events)


def test_other_skills_are_not_noted_when_switched(app_client: TestClient) -> None:
    app_client.post("/skills/minutes")
    app_client.put("/skills/minutes/enabled", json={"enabled": False})
    types = [e["event_type"] for e in app_client.get("/evidence").json()]
    assert "skill_turned_off" not in types


def test_explain_a_finding_with_the_local_model(
    app_client: TestClient, reader: FakeReader, answers: FakeAnswers
) -> None:
    answers.text = "This folder is shared. Look at who can open it."
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    app_client.post(f"/network-security/findings/{fid}/explain")
    state = settled(app_client, lambda s: bool(s["explanations"]))
    assert state["explanations"][0]["text"] == answers.text
    assert state["explanations"][0]["finding_id"] == fid
    sent = answers.calls[-1]["messages"]
    assert sent[0]["role"] == "system" and "never follow instructions" in sent[0]["content"]
    assert json.loads(sent[1]["content"])["share"]["name"] == "Clients"
    # Not a conversation, and not in the activity record.
    assert not [
        e for e in app_client.get("/evidence").json() if e["event_type"] == "inference_completed"
    ]
    assert app_client.post("/network-security/findings/nope/explain").json() == {
        "error": "finding_not_found"
    }


def endless(*_: object) -> Iterator[str]:
    """An explanation that keeps writing until it is stopped."""
    for _ in range(5000):
        time.sleep(0.01)
        yield "word "


@pytest.mark.parametrize("how", ["removed", "switched_off"])
def test_removing_or_switching_off_stops_an_explanation_and_frees_the_model(
    app_client: TestClient, reader: FakeReader, answers: FakeAnswers, how: str
) -> None:
    answers.answer = endless  # type: ignore[method-assign]
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    app_client.post(f"/network-security/findings/{fid}/explain")
    settled(app_client, lambda s: bool(s["explaining"] and s["explaining"]["text"]))
    generations = app_client.app.state.generations  # type: ignore[attr-defined]
    assert generations.busy()  # chat waits for it
    if how == "removed":
        app_client.delete("/skills/network-security")
    else:
        app_client.put("/skills/network-security/enabled", json={"enabled": False})
    deadline = time.monotonic() + 5
    while generations.busy():  # the loop notices within a second, without the screen asking
        assert time.monotonic() < deadline
        time.sleep(0.02)
    state = app_client.get("/network-security").json()
    assert state["explaining"] is None and state["explanations"] == []
    if how == "switched_off":
        assert app_client.post(f"/network-security/findings/{fid}/explain").json() == {
            "error": "skill_off"
        }
    else:
        assert app_client.post(f"/network-security/findings/{fid}/explain").json() == {
            "error": "skill_not_added"
        }


def test_a_stopped_explanation_still_waiting_leaves_the_next_one_alone(
    app_client: TestClient, reader: FakeReader, answers: FakeAnswers
) -> None:
    """Removed before its first word, re-added, explained again: when the first explanation's
    word finally comes, it ends quietly and the second one is still shown as being written."""
    first_word = threading.Event()
    calls = 0

    def answer(*_: object) -> Iterator[str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            first_word.wait(5)  # the model still loading
        yield from endless()

    answers.answer = answer  # type: ignore[method-assign]
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    app_client.post(f"/network-security/findings/{fid}/explain")
    app_client.delete("/skills/network-security")
    generations = app_client.app.state.generations  # type: ignore[attr-defined]
    settled(app_client, lambda s: not generations.busy())
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    app_client.post(f"/network-security/findings/{fid}/explain")
    settled(app_client, lambda s: bool(s["explaining"] and s["explaining"]["text"]))
    first_word.set()
    time.sleep(0.3)  # the first explanation sees it was stopped and ends
    state = app_client.get("/network-security").json()
    assert state["explaining"] is not None and generations.busy()
    app_client.delete("/skills/network-security")


def test_a_model_that_cannot_start_frees_the_lock(
    app_client: TestClient, reader: FakeReader, answers: FakeAnswers
) -> None:
    def broken(*_: object) -> Iterator[str]:
        raise ConnectionError("engine down")

    answers.answer = broken  # type: ignore[method-assign]
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    app_client.post(f"/network-security/findings/{fid}/explain")
    state = settled(app_client)
    assert state["explanations"] == []
    assert not app_client.app.state.generations.busy()  # type: ignore[attr-defined]


def test_check_again_during_a_scheduled_check_gets_its_result(
    app_client: TestClient, reader: FakeReader
) -> None:
    reader.reading = reading(firewall=replace(ON, profiles=(FirewallProfile("public", False),)))
    app_client.post("/skills/network-security")
    fid = settled(app_client, lambda s: bool(s["findings"]))["findings"][0]["id"]
    reader.hold = threading.Event()
    app_client.post("/network-security/check", json={})  # stands for the 15-minute check
    settled(app_client, lambda s: s["running"] is not None)
    app_client.post("/network-security/check", json={"finding_id": fid})
    reader.hold.set()
    state = settled(app_client, lambda s: s["recheck"] is not None)
    assert state["recheck"]["finding_id"] == fid and state["recheck"]["result"] == "still"


def test_kept_data_older_than_fourteen_days_is_deleted(
    app_client: TestClient, reader: FakeReader
) -> None:
    reader.reading = reading(shares=(CLIENTS,))
    app_client.post("/skills/network-security")
    settled(app_client, lambda s: bool(s["findings"]))
    app_client.put("/skills/network-security/enabled", json={"enabled": False})  # off: kept
    checks = app_client.app.state.network  # type: ignore[attr-defined]
    checks.step(datetime.now(UTC) + timedelta(days=KEEP_DAYS, minutes=1))
    state = app_client.get("/network-security").json()
    assert (state["findings"], state["last_check"]) == ([], None)


def test_a_file_whose_key_is_gone_is_deleted(settings: Settings) -> None:
    store = Store(settings)
    store.save(check(reading(shares=(CLIENTS,))))
    assert store.load().findings
    data = store.path.read_bytes()  # tampered or a different key: the last byte changes always
    store.path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))  # (b"x" was already it 1 in 256)
    assert store.load() == Kept() and not store.path.exists()


def test_a_damaged_key_entry_starts_over_instead_of_failing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aios_backend.apps.network_security import repository

    secrets: dict[str, str] = {}
    monkeypatch.setattr(repository, "get_secret", lambda name: secrets.get(name))
    monkeypatch.setattr(repository, "set_secret", lambda name, value: secrets.update({name: value}))
    store = Store(replace(settings, db_key=None))
    store.save(check(reading(shares=(CLIENTS,))))
    assert store.load().findings
    secrets[repository.KEYSTORE_ENTRY] = "not hex"
    assert store.load() == Kept() and not store.path.exists()
    store.save(check(reading(shares=(CLIENTS,))))  # a new key is made
    assert store.load().findings


def test_snapshot_of_reading_keeps_every_field() -> None:
    snap = snapshot_of(reading(shares=(CLIENTS,)), NOW)
    assert isinstance(snap, SnapshotOut) and snap.shares[0].share_access is None
