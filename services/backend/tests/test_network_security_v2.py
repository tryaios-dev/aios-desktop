"""Network security version 2 (proposal of 2 December 2026: F6, F7, R2, R7, R9-R11; ADR 0020).

Administrator mode is one approval for a few listed Windows changes, made by a script that runs
once; the collector then reads Windows' own logs as a standard user. Fixed checks over those logs
make the findings (failed sign-ins); each program's history is kept
for 14 days. Windows itself is checked on a Windows computer; here fakes stand in, and the parsers
of Windows' answers are tested on their own.
"""

import json
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers
from tests.test_network_security import BROWSER, UPDATER, WEB, FakeReader, reading

from aios_backend.apps.network_security import watch
from aios_backend.apps.network_security.schemas import (
    ConnectedOut,
    FindingOut,
    Recent,
    SignInEvent,
)
from aios_backend.apps.network_security.service import facts
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_common.platforms.network import Connected
from aios_common.platforms.network_logs import (
    AdminError,
    AdminProblem,
    AdminState,
    Contact,
    FailedSignIn,
    LogReading,
    LogUnchecked,
    Lookup,
    NetworkLogs,
)
from aios_common.platforms.windows.network_logs import (
    ADMIN_SCRIPT,
    LOGS_SCRIPT,
    parse_logs,
    parse_state,
)
from db.session import Database

NOW = datetime(2026, 12, 11, 2, 30, tzinfo=UTC)
LAN = "192.168.1.23"
NET = "198.51.100.9"


def sign_ins(n: int, source: str | None = LAN, every: float = 30, kind: int = 3) -> list:
    return [
        SignInEvent(
            at=NOW + timedelta(seconds=i * every),
            logon_type=kind,
            source=source,
            workstation="KALI" if source else None,
            place="local_network" if source == LAN else "internet" if source else None,
            unknown_account=i % 2 == 0,
        )
        for i in range(n)
    ]


def found(recent: Recent, before: list[FindingOut] | None = None) -> list[FindingOut]:
    return watch.log_findings(recent, before or [], NOW + timedelta(hours=1))[0]


# ------------------------------------------------------------------ F7 failed sign-ins
def test_f7_a_burst_of_failed_sign_ins_from_one_place_is_a_finding() -> None:
    out = found(Recent(sign_ins=sign_ins(41, every=14)))
    assert [(f.kind, f.label) for f in out] == [("failed_sign_ins", "new")]
    burst = out[0].burst
    assert burst is not None
    # The busiest 10 minutes: 41 attempts 14 s apart, 43 in 10 minutes at most.
    assert burst.source == LAN and burst.place == "local_network" and burst.workstation == "KALI"
    assert burst.count == 41 and burst.minutes == 10 and burst.logon_types == [3]
    assert burst.unknown_accounts == 21  # the names typed are never kept, only whether they exist


def test_f7_too_few_spread_out_or_typed_at_this_computer_is_not_a_finding() -> None:
    assert found(Recent(sign_ins=sign_ins(9))) == []
    assert found(Recent(sign_ins=sign_ins(20, every=120))) == []  # 5 in any 10 minutes
    # A wrong PIN typed at this computer says nothing about where an attempt came from.
    assert found(Recent(sign_ins=sign_ins(30, source=None, kind=2))) == []
    # Remote Desktop counts.
    assert [f.kind for f in found(Recent(sign_ins=sign_ins(10, source=NET, kind=10)))] == [
        "failed_sign_ins"
    ]


def test_f7_a_burst_across_two_checks_is_one_burst() -> None:
    events = sign_ins(12, every=40)  # 8 minutes in all
    first = watch.keep_recent(Recent(), events[:6])
    assert found(first) == []
    second = watch.keep_recent(watch.tail(first), events[6:])
    out = found(second)
    assert len(out) == 1 and out[0].burst is not None and out[0].burst.count == 12
    # Read twice (a cursor that did not move), an entry still counts once.
    assert len(watch.keep_recent(second, events[6:]).sign_ins) == 12
    # What is read again is the last ten minutes before the newest entry, however old it is.
    old = sign_ins(3, every=400)
    assert watch.tail(Recent(sign_ins=old)).sign_ins == old[1:]


def test_f7_the_same_burst_grows_a_later_one_is_new_again() -> None:
    first, fresh = watch.log_findings(Recent(sign_ins=sign_ins(10)), [], NOW)
    assert fresh and first[0].burst is not None
    marked = [first[0].model_copy(update={"label": "listening"})]  # a label a later check kept
    grown, fresh = watch.log_findings(Recent(sign_ins=sign_ins(15)), marked, NOW)
    assert not fresh and grown[0].burst is not None and grown[0].burst.count == 15
    assert grown[0].label == "listening" and grown[0].first_seen == first[0].first_seen
    later = [e.model_copy(update={"at": e.at + timedelta(hours=3)}) for e in sign_ins(10, every=10)]
    renewed, fresh = watch.log_findings(Recent(sign_ins=later), grown, NOW)
    assert fresh and renewed[0].label == "new" and renewed[0].first_seen == first[0].first_seen


def test_log_findings_stay_fourteen_days_after_the_burst() -> None:
    out, _ = watch.log_findings(Recent(sign_ins=sign_ins(10)), [], NOW)
    assert watch.log_findings(Recent(), out, NOW + timedelta(days=13))[0] == out
    assert watch.log_findings(Recent(), out, NOW + timedelta(days=15))[0] == []


def test_the_model_gets_a_burst_without_when_it_was() -> None:
    finding = found(Recent(sign_ins=sign_ins(10)))[0]
    data = json.loads(facts(finding))
    assert data["kind"] == "failed_sign_ins" and data["burst"]["count"] == 10
    assert data["burst"]["minutes"] == 5
    assert "started_at" not in data["burst"] and "ended_at" not in data["burst"]
    assert "first_seen" not in data and "last_seen" not in data


# ------------------------------------------------------------------ F6 history
def test_f6_history_from_the_checks_by_day_and_at_night() -> None:
    connected = [ConnectedOut.model_validate({"program": _program(UPDATER), "remotes": [_web()]})]
    history = watch.add_history([], watch.from_checks(connected, NOW), {}, NOW)
    later = NOW + timedelta(days=1)
    history = watch.add_history(history, watch.from_checks(connected, later), {}, later)
    assert [p.name for p in history] == ["updater.exe"]
    dest = history[0].destinations[0]
    assert (dest.address, dest.port, dest.place) == ("203.0.113.7", 443, "internet")
    assert sum(dest.days.values()) == 2 and dest.first_seen == NOW and dest.last_seen == later
    # 02:30 in UTC: at night on a computer in Europe or the UK; not counted elsewhere.
    assert dest.night == sum(1 for at in (NOW, later) if at.astimezone().hour in watch.NIGHT_HOURS)


def test_f6_history_names_the_sites_a_program_looked_up() -> None:
    key = watch.program_key(UPDATER.path, UPDATER.name)
    seen = [watch.Seen(NOW, key, "updater.exe", UPDATER.path, "203.0.113.7", 443, "internet")]
    names = watch.site_names([(key, "updates.example", ("203.0.113.7",))])
    history = watch.add_history([], seen, names, NOW)
    assert history[0].destinations[0].names == ["updates.example"]
    assert key == UPDATER.key  # the same program as the checks see it


def test_f6_history_leaves_out_announcements_to_every_device() -> None:
    # Found on the VM: msedge.exe listed 224.0.0.251 and ff02::fb (port 5353) as places.
    seen = [
        watch.Seen(NOW, "c:\\e.exe", "e.exe", "C:\\e.exe", address, port, "local_network")
        for address, port in (("224.0.0.251", 5353), ("ff02::fb", 5353), ("255.255.255.255", 67))
    ] + [watch.Seen(NOW, "c:\\e.exe", "e.exe", "C:\\e.exe", "192.168.1.1", 53, "local_network")]
    history = watch.add_history([], seen, {}, NOW)
    assert [d.address for d in history[0].destinations] == ["192.168.1.1"]


def test_f6_history_keeps_fourteen_days_and_a_limit() -> None:
    key = "c:\\a.exe"
    seen = [
        watch.Seen(NOW, key, "a.exe", "C:\\a.exe", f"203.0.113.{i}", 443, "internet")
        for i in range(watch.MAX_DESTINATIONS + 5)
    ]
    history = watch.add_history([], seen, {}, NOW)
    assert len(history[0].destinations) == watch.MAX_DESTINATIONS
    assert history[0].more_destinations == 5
    assert not watch.has_old(history, NOW + timedelta(days=13))
    assert watch.has_old(history, NOW + timedelta(days=15))
    assert watch.add_history(history, [], {}, NOW + timedelta(days=15)) == []


def _program(p: object) -> dict:
    return {
        "key": p.key,  # type: ignore[attr-defined]
        "name": p.name,  # type: ignore[attr-defined]
        "path": p.path,  # type: ignore[attr-defined]
        "publisher": {"status": "none"},
    }


def _web() -> dict:
    return {"address": WEB.address, "port": WEB.port, "place": WEB.place}


# ------------------------------------------------------------------ Windows' answers
def test_failed_sign_ins_are_read_without_names_and_odd_entries_left_out() -> None:
    out = parse_logs(
        {
            "sign_ins": [
                {
                    "at": "2026-12-11T02:30:00Z",
                    "type": 3,
                    "address": LAN,
                    "workstation": "KALI",
                    "unknown_account": True,
                },
                {"at": "2026-12-11T02:31:00Z", "type": 2, "address": "-", "workstation": "-"},
                {"at": "not a time", "type": 3},
                {"at": "2026-12-11T02:32:00Z", "type": "3"},
            ],
            "sign_ins_last": "812",
            "sign_ins_more": True,
            "activity_log_error": "not_on",
        },
        {"sign_ins": "700"},
    )
    assert out.sign_ins == (
        FailedSignIn(
            datetime(2026, 12, 11, 2, 30, tzinfo=UTC), 3, LAN, "KALI", "local_network", True
        ),
        FailedSignIn(datetime(2026, 12, 11, 2, 31, tzinfo=UTC), 2, None, None, None, False),
    )
    assert out.cursors == {"sign_ins": "812"} and out.more == ("sign_ins",)
    assert out.unchecked == (LogUnchecked("activity_log", "not_on"),)
    assert out.contacts is None and out.lookups is None


def test_the_activity_log_gives_contacts_and_lookups() -> None:
    out = parse_logs(
        {
            "sign_ins_error": "access_denied",
            "activity_log": [
                {
                    "kind": "contact",
                    "at": "2026-12-11T02:30:00Z",
                    "image": "C:\\Users\\Sam\\AppData\\Local\\updater.exe",
                    "address": "203.0.113.7",
                    "port": 443,
                },
                {
                    "kind": "contact",
                    "at": "2026-12-11T02:30:00Z",
                    "image": "C:\\x.exe",
                    "address": "127.0.0.1",
                    "port": 80,
                },
                {
                    "kind": "lookup",
                    "at": "2026-12-11T02:29:59Z",
                    "image": "C:\\Users\\Sam\\AppData\\Local\\updater.exe",
                    "name": "updates.example",
                    "results": "type:  5 cdn.example;::ffff:203.0.113.7;2001:db8::1;",
                },
            ],
            "activity_log_last": "99",
        },
        {},
    )
    assert out.sign_ins is None and out.unchecked == (LogUnchecked("sign_ins", "access_denied"),)
    assert out.contacts is not None and len(out.contacts) == 1  # this computer is left out
    assert out.contacts[0].program_name == "updater.exe"
    assert out.lookups is not None and out.lookups[0].addresses == ("203.0.113.7", "2001:db8::1")
    assert out.cursors == {"activity_log": "99"}


def test_the_record_of_changes_counts_as_off_when_odd() -> None:
    assert parse_state(None) == AdminState(False, {})
    assert parse_state({"on": "yes"}).on is False
    state = parse_state(
        {
            "on": True,
            "at": "2026-12-11T09:00:00Z",
            "sources": {"sign_ins": "ready", "firewall_log": "ready", "activity_log": "odd"},
        }
    )
    assert state.on and state.since == datetime(2026, 12, 11, 9, tzinfo=UTC)
    # A log from an older record is left out; an odd state counts as failed.
    assert dict(state.sources) == {"sign_ins": "ready", "activity_log": "failed"}


# ------------------------------------------------------------------ the scripts
@pytest.mark.parametrize(
    "script", [ADMIN_SCRIPT, LOGS_SCRIPT, ADMIN_SCRIPT.with_name("network-sysmon.xml")]
)
def test_the_version_2_files_ship_as_plain_ascii_files(script: Path) -> None:
    script.read_bytes().decode("ascii")  # Windows PowerShell 5.1 reads no-BOM files as ANSI
    spec = Path(__file__).resolve().parents[3] / "build" / "backend" / "backend.spec"
    assert '"platforms/windows/*.ps1", "platforms/windows/*.xml"' in spec.read_text(
        encoding="utf-8"
    )


def test_r7_administrator_mode_clears_no_log_and_runs_nothing_afterwards() -> None:
    text = ADMIN_SCRIPT.read_text(encoding="ascii").lower()
    for never in (
        "wevtutil cl",
        "clear-eventlog",
        "clear-winevent",
        "remove-eventlog",
        "new-service",
        "register-scheduledtask",
        "schtasks",
        "sc.exe create",
    ):
        assert never not in text, never
    # It only changes what it writes down first, and "Off" reads that record.
    assert text.index("save $r") < text.index("auditpol /set")
    assert "$mode" in text and "validatepattern('^s-1-(5-21|12-1)-" in text


def test_f8_is_left_out_administrator_mode_does_not_touch_the_firewall() -> None:
    text = ADMIN_SCRIPT.read_text(encoding="ascii").lower()
    for never in ("netfirewall", "netsh", "logblocked", "mpssvc", "0cce9225"):
        assert never not in text, never


def test_r11_the_activity_log_settings_as_shipped_record_no_file_and_make_no_lookups() -> None:
    xml = ADMIN_SCRIPT.with_name("network-sysmon.xml").read_text(encoding="ascii")
    assert "<DnsLookup>False</DnsLookup>" in xml and "<CheckRevocation>False" in xml
    for kind in ("FileCreate", "FileDelete", "ProcessCreate", "RegistryEvent", "ClipboardChange"):
        assert re.search(rf'<{kind} onmatch="include" />', xml), kind


@pytest.mark.parametrize(
    ("sid", "ok"),
    [
        ("S-1-5-21-1004336348-1177238915-682003330-1001", True),  # local or domain account
        ("S-1-12-1-1234567890-1234567890-1234567890-1234567890", True),  # Microsoft Entra ID
        ("S-1-5-18", False),  # SYSTEM
        ("S-1-5-32-544", False),  # Administrators
        ("S-1-12-1-1-2-3", False),
    ],
)
def test_the_person_may_be_a_local_domain_or_entra_id_account(sid: str, ok: bool) -> None:
    text = ADMIN_SCRIPT.read_text(encoding="ascii")
    patterns = re.findall(r"ValidatePattern\('([^']+)'\)", text)
    patterns += re.findall(r"\$sidPattern = '([^']+)'", text)
    assert len(patterns) == 2 and patterns[0] == patterns[1]
    assert bool(re.match(patterns[0], sid)) is ok


def test_off_fails_while_a_change_is_still_in_place() -> None:
    """Each command that puts something back is checked, so Off never reports done (and never
    deletes the record) while auditing, a log's access entry or Sysmon is still as AIOS left it."""
    text = ADMIN_SCRIPT.read_text(encoding="ascii")
    off = text[text.index("function TurnOff") : text.index("# Dot-sourced")]
    lines = off.splitlines()
    for command in ("sysmon.exe') -u", 'wevtutil sl $log "/ca:$put"', "auditpol /set"):
        at = next(i for i, line in enumerate(lines) if command in line)
        assert "if ($LASTEXITCODE -ne 0) { $failed = $true }" in lines[at + 1], command
    assert "} catch {}" not in off
    assert off.index('if ($failed) { throw "off" }') < off.index("DeleteSubKeyTree")


def test_a_cleared_log_is_read_again_from_the_last_day() -> None:
    """A cleared log numbers its records from 1 again: reading from the old record number would
    find nothing, unseen. Caught when the newest record is below it, and also when the log filled
    past it again before the next check (the record with that number was written at another
    time). A log that overwrote records not read yet is read from its oldest, and says so."""
    text = LOGS_SCRIPT.read_text(encoding="ascii")
    events = text[text.index("function Events") : text.index("function Fields")]
    assert "$top.RecordId -lt [long]$after" in events
    assert "$oldest[0].RecordId -gt [long]$after + 1" in events and '_lost"] = $true' in events
    assert '"*[System[EventRecordID=$after]]"' in events
    assert '(Stamp $last[0]) -ne "$at"' in events
    assert events.count("timediff(@SystemTime) <= 86400000") == 3
    read = text[text.index("function Read") :]
    assert '$out["${name}_at"]' in read


def test_the_read_position_moves_past_entries_that_do_not_match() -> None:
    """Where the next read starts is the newest record checked, matching or not. Kept at the
    last match, a log with no failed sign-ins for a while would fill and overwrite past it, and
    every check would then say entries were lost. Only records up to the newest one seen when
    the read began are read, so none written during the read is skipped."""
    text = LOGS_SCRIPT.read_text(encoding="ascii")
    read = text[text.index("function Read") : text.index("$out = [ordered]@{}")]
    assert "$top = One $log '*'" in read
    assert "$next = if ($cut) { $found[-1] } else { $top[0] }" in read
    assert '$out["${name}_last"] = [string]$next.RecordId' in read
    assert '$out["${name}_at"] = Stamp $next' in read
    events = text[text.index("function Events") : text.index("function Fields")]
    assert '$upTo = "EventRecordID <= $($top.RecordId)"' in events
    assert "and $since and $upTo]]" in events
    # "More" is only a read cut at the most entries; lost entries are their own answer.
    assert '$out["${name}_more"] = $cut' in read


def test_entries_a_full_log_deleted_before_they_were_read_are_said() -> None:
    out = parse_logs(
        {
            "sign_ins": [],
            "sign_ins_last": "900",
            "sign_ins_lost": True,
            "activity_log": [],
            "activity_log_last": "77",
            "activity_log_more": True,
        },
        {},
    )
    assert out.lost == ("sign_ins",) and out.more == ("activity_log",)


def test_the_cursor_keeps_when_the_last_record_was_written() -> None:
    out = parse_logs(
        {
            "sign_ins": [],
            "sign_ins_last": "812",
            "sign_ins_at": "134101992000000000",
            "activity_log": [],
            "activity_log_last": "77",
            "activity_log_at": "",
            "activity_log_more": True,
        },
        {"activity_log_at": "133"},
    )
    assert out.cursors == {
        "sign_ins": "812",
        "sign_ins_at": "134101992000000000",
        "activity_log": "77",
    }
    assert out.more == ("activity_log",)


def test_the_logs_script_reads_no_account_name() -> None:
    text = LOGS_SCRIPT.read_text(encoding="ascii")
    assert "TargetUserName" not in text and "SubjectUserName" not in text


@pytest.mark.skipif(sys.platform != "win32", reason="runs Windows PowerShell")
def test_the_logs_script_answers_on_windows() -> None:
    """The real script on the CI runner: each log is read, or says why not."""
    from aios_common.platforms.windows.network import run_powershell

    raw, _ = run_powershell(json.dumps({"max": 5}), threading.Event(), script=LOGS_SCRIPT)
    assert raw is not None
    out = parse_logs(raw, {})
    assert (out.sign_ins is None) == any(u.source == "sign_ins" for u in out.unchecked), raw


# ------------------------------------------------------------------ through the API
class FakeLogs(NetworkLogs):
    def __init__(self) -> None:
        self.admin = AdminState(False, {})
        self.problem: AdminProblem | None = None
        self.reading = LogReading((), (), None, None)
        self.reads: list[dict[str, str]] = []
        self.hold: threading.Event | None = None

    def state(self) -> AdminState:
        return self.admin

    def turn_on(self, stop: threading.Event) -> AdminState:
        if self.hold is not None:
            self.hold.wait(5)
        if self.problem is not None:
            raise AdminError(self.problem)
        self.admin = AdminState(
            True,
            {"sign_ins": "ready", "activity_log": "not_available"},
            NOW,
        )
        return self.admin

    def turn_off(self, stop: threading.Event) -> AdminState:
        if self.problem is not None:
            raise AdminError(self.problem)
        self.admin = AdminState(False, {})
        return self.admin

    def read(self, cursors: Mapping[str, str], stop: threading.Event) -> LogReading:
        self.reads.append(dict(cursors))
        return self.reading


@pytest.fixture
def logs() -> FakeLogs:
    return FakeLogs()


@pytest.fixture
def client(
    settings: Settings, db: Database, answers: FakeAnswers, logs: FakeLogs
) -> Iterator[TestClient]:
    reader = FakeReader()
    reader.reading = reading(connected=(Connected(BROWSER, (WEB,)),))
    app = create_app(
        settings, db, answers, network_reader=lambda: reader, network_logs=lambda: logs
    )
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        yield c


def wait(client: TestClient, until: Callable[[dict], bool]) -> dict:
    deadline = time.monotonic() + 5
    while True:
        state: dict = client.get("/network-security").json()
        if until(state):
            return state
        assert time.monotonic() < deadline, state
        time.sleep(0.02)


def just_now() -> datetime:
    """For what goes through the app: it runs on the real clock and drops what is older than
    KEEP_DAYS, so events at the fixed NOW would go missing two weeks later."""
    return datetime.now(UTC) - timedelta(minutes=5)


def idle(state: dict) -> bool:
    return state["running"] is None and state["admin"]["busy"] is None


def test_r1_administrator_mode_is_off_by_default_and_needs_the_skill_on(
    client: TestClient, logs: FakeLogs
) -> None:
    state = client.get("/network-security").json()
    assert state["admin"] == {
        "on": False,
        "since": None,
        "sources": {},
        "busy": None,
        "problem": None,
        "folders": [],
        "folders_unread": [],
        "folders_off": None,
    }
    assert client.post("/network-security/admin", json={"on": True}).json() == {
        "error": "skill_not_added"
    }
    assert client.post("/skills/network-security").status_code == 200
    wait(client, lambda s: s["last_check"] is not None)
    assert logs.reads == []  # version 1 only until administrator mode is on
    assert (
        client.put("/skills/network-security/enabled", json={"enabled": False}).status_code == 200
    )
    assert client.post("/network-security/admin", json={"on": True}).json() == {
        "error": "skill_off"
    }


def test_r2_one_approval_then_the_logs_are_read_with_each_check(
    client: TestClient, logs: FakeLogs
) -> None:
    client.post("/skills/network-security")
    wait(client, lambda s: s["last_check"] is not None)
    at = just_now()
    logs.reading = LogReading(
        tuple(
            FailedSignIn(at + timedelta(seconds=i), 3, LAN, "KALI", "local_network", False)
            for i in range(12)
        ),
        (Contact(at, UPDATER.path, "updater.exe", "203.0.113.7", 443, "internet"),),
        (Lookup(at, UPDATER.path, "updater.exe", "updates.example", ("203.0.113.7",)),),
        {"sign_ins": "12", "activity_log": "300"},
        (LogUnchecked("activity_log", "not_on"),),
    )
    client.post("/network-security/admin", json={"on": True})
    state = wait(client, lambda s: idle(s) and s["admin"]["on"] and len(logs.reads) > 0)
    state = wait(
        client, lambda s: idle(s) and any(f["kind"] == "failed_sign_ins" for f in s["findings"])
    )
    assert state["admin"]["sources"]["activity_log"] == "not_available"
    assert state["unseen"] is True
    assert {"part": "logs", "reason": "not_on", "item": "activity_log"} in state["last_check"][
        "unchecked"
    ]
    assert logs.reads[0] == {}  # the first read: from the last day

    client.post("/network-security/check", json={})
    wait(client, lambda s: idle(s) and len(logs.reads) > 1)
    assert logs.reads[-1] == {"sign_ins": "12", "activity_log": "300"}  # from where it was left

    history = client.get("/network-security/history").json()
    assert history["keep_days"] == 14 and history["activity_log"] is False
    # The checks before administrator mode added the browser; the activity log, the updater
    # with the site it looked up.
    programs = {p["name"]: p for p in history["programs"]}
    assert set(programs) == {"browser.exe", "updater.exe"}
    assert programs["updater.exe"]["destinations"][0]["names"] == ["updates.example"]


def test_lost_entries_show_as_not_checked(client: TestClient, logs: FakeLogs) -> None:
    client.post("/skills/network-security")
    wait(client, lambda s: s["last_check"] is not None)
    logs.reading = LogReading((), (), (), {"sign_ins": "900"}, lost=("sign_ins",))
    client.post("/network-security/admin", json={"on": True})
    state = wait(client, lambda s: idle(s) and s["admin"]["on"] and len(logs.reads) > 0)
    assert {"part": "logs", "reason": "overwritten", "item": "sign_ins"} in state["last_check"][
        "unchecked"
    ]
    logs.reading = LogReading((), (), (), {"sign_ins": "950"})
    client.post("/network-security/check", json={})
    state = wait(client, lambda s: idle(s) and len(logs.reads) > 1)
    assert not any(u["reason"] == "overwritten" for u in state["last_check"]["unchecked"])


def test_a_declined_approval_changes_nothing_and_says_so(
    client: TestClient, logs: FakeLogs
) -> None:
    client.post("/skills/network-security")
    wait(client, lambda s: s["last_check"] is not None)
    logs.problem = "declined"
    client.post("/network-security/admin", json={"on": True})
    state = wait(client, idle)
    assert state["admin"]["on"] is False and state["admin"]["problem"] == "declined"
    logs.problem = None
    client.post("/network-security/admin", json={"on": True})
    state = wait(client, lambda s: idle(s) and s["admin"]["on"])
    assert state["admin"]["problem"] is None


def test_one_switch_at_a_time(client: TestClient, logs: FakeLogs) -> None:
    client.post("/skills/network-security")
    wait(client, lambda s: s["last_check"] is not None)
    logs.hold = threading.Event()
    state = client.post("/network-security/admin", json={"on": True}).json()
    assert state["admin"]["busy"] == "on"  # Windows' prompt is open
    assert client.post("/network-security/admin", json={"on": False}).json() == {"error": "busy"}
    logs.hold.set()
    wait(client, lambda s: idle(s) and s["admin"]["on"])


def test_r7_switching_off_works_also_after_the_skill_is_removed(
    client: TestClient, logs: FakeLogs
) -> None:
    client.post("/skills/network-security")
    wait(client, lambda s: s["last_check"] is not None)
    client.post("/network-security/admin", json={"on": True})
    wait(client, lambda s: idle(s) and s["admin"]["on"])
    assert client.delete("/skills/network-security").status_code in (200, 204)
    # Windows' changes are still in place: the screen offers to put them back.
    state = client.get("/network-security").json()
    assert state["added"] is False and state["admin"]["on"] is True
    client.post("/network-security/admin", json={"on": False})
    state = wait(client, lambda s: idle(s) and not s["admin"]["on"])
    assert state["admin"]["problem"] is None


def test_history_needs_the_skill(client: TestClient) -> None:
    assert client.get("/network-security/history").json() == {"error": "skill_not_added"}


def test_the_platform_base_has_no_administrator_mode() -> None:
    base = NetworkLogs()
    assert base.state().on is False
    with pytest.raises(AdminError) as raised:
        base.turn_on(threading.Event())
    assert raised.value.problem == "not_this_os"
    out = base.read({"sign_ins": "5"}, threading.Event())
    assert out.cursors == {"sign_ins": "5"} and {u.reason for u in out.unchecked} == {"not_this_os"}


@pytest.mark.skipif(sys.platform != "win32", reason="reads the registry")
def test_the_windows_record_is_off_when_there_is_none() -> None:
    from aios_common.platforms.windows.network_logs import WindowsNetworkLogs

    out = WindowsNetworkLogs("SOFTWARE\\AIOS\\NoSuchRecordForTests").read({}, threading.Event())
    assert {u.reason for u in out.unchecked} == {"not_on"}


def test_the_record_is_where_only_administrators_can_make_it() -> None:
    """Review of #51: a record in %ProgramData% could be planted by any program, and "Switch on"
    then "put back" what it said, as administrator. It now lives under HKLM\\SOFTWARE, is read
    only while only administrators can change it, and holds only what AIOS writes."""
    text = ADMIN_SCRIPT.read_text(encoding="ascii")
    lower = text.lower()
    assert "programdata" not in lower and "changes.json" not in lower
    assert "$keyPath = 'SOFTWARE\\AIOS\\NetworkSecurity'" in text
    assert "SetAccessRuleProtection($true, $false)" in text
    # Read only through LoadRecord, which checks the owner and access list first.
    assert text.count("GetValue('Changes')") == 2
    load = text[text.index("function LoadRecord") : text.index("function ChannelAccess")]
    assert load.index("AdminOnly $key") < load.index("GetValue('Changes')")
    assert "@('Security', $sysmonLog)" in load and "@('No Auditing', 'Success')" in load
    off = text[text.index("function TurnOff") : text.index("# Dot-sourced")]
    assert "$r = LoadRecord" in off and "Get-Content" not in off


def test_off_only_takes_out_aios_entry_and_leaves_a_sysmon_that_is_not_aios() -> None:
    text = ADMIN_SCRIPT.read_text(encoding="ascii")
    off = text[text.index("function TurnOff") : text.index("# Dot-sourced")]
    # A log's access list is never set to a value from the record: only AIOS's entry comes out.
    assert ".before" not in off and "$now.Replace($ace, '')" in off
    assert off.index("(SysmonRules) -eq $r.sysmon.rules") < off.index("sysmon.exe') -u")


@pytest.mark.skipif(sys.platform != "win32", reason="runs Windows PowerShell")
def test_a_record_key_a_normal_user_can_change_is_refused() -> None:
    """The real check, on a key this (normal) user owns."""
    import os
    import subprocess
    import uuid

    name = f"Software\\AIOS-test-{uuid.uuid4().hex}"
    command = (
        f". '{ADMIN_SCRIPT}' -Mode Off -UserSid S-1-5-21-1-2-3-4; "
        f"$k = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('{name}'); "
        "try { AdminOnly $k } finally { $k.Close(); "
        f"[Microsoft.Win32.Registry]::CurrentUser.DeleteSubKeyTree('{name}') }}"
    )
    root = os.environ.get("SystemRoot", "C:\\Windows")
    powershell = f"{root}\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
    out = subprocess.run(  # noqa: S603 - the fixed command above, no outside input
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert out.stdout.strip() == "False"


def test_the_first_look_after_adding_shows_the_check_running(
    settings: Settings, db: Database, answers: FakeAnswers
) -> None:
    """Found on the VM: the check started on the next tick, so the screen that asked showed
    "Check now" while it ran. A due check now starts when the state is asked for."""
    reader = FakeReader()
    reader.hold = threading.Event()
    app = create_app(settings, db, answers, network_reader=lambda: reader)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        c.post("/skills/network-security")
        assert c.get("/network-security").json()["running"] is not None
        reader.hold.set()
        wait(c, lambda s: s["running"] is None and s["last_check"] is not None)
