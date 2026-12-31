"""Network security version 2: folder watch (F9) and known attack patterns (F10); ADR 0021.

F9: the person's Desktop, Documents and Pictures, fixed when administrator mode is switched on;
Sysmon notes files made or deleted there, the collector keeps counts per program and folder, never
a file's name (R11). F10: the seven checks agreed with arbaz07, made from reviewed SigmaHQ rules
when AIOS is built; each finding names the rule's author (DRL 1.1). Only Sysmon's events 3 and 22:
no program starts are logged.
"""

import importlib.util
import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from tests.test_network_security_v2 import (  # noqa: F401 (fixtures)
    ADMIN_SCRIPT,
    LOGS_SCRIPT,
    NOW,
    FakeLogs,
    client,
    found,
    idle,
    just_now,
    logs,
    wait,
)

from aios_backend.apps.network_security import watch
from aios_backend.apps.network_security.schemas import FileChangeEvent, Recent, SignInEvent
from aios_backend.apps.network_security.service import facts
from aios_common.platforms import known_patterns
from aios_common.platforms.network_logs import Contact, FileChange, LogReading, Lookup
from aios_common.platforms.windows.network_logs import (
    PATTERNS,
    match_patterns,
    parse_logs,
    parse_state,
)

ROOT = Path(__file__).resolve().parents[3]
EDITOR = "C:\\Program Files\\Editor\\editor.exe"
ODD = "C:\\Users\\Public\\run.exe"
CHECKS = known_patterns.load(PATTERNS)


def changes(
    n: int,
    every: float = 0.5,
    path: str = ODD,
    folder: Literal["desktop", "documents", "pictures"] = "documents",
    start: int = 0,
) -> list[FileChangeEvent]:
    return [
        FileChangeEvent(
            at=NOW + timedelta(seconds=(start + i) * every),
            program_path=path,
            program_name=path.rsplit("\\", 1)[-1],
            folder=folder if i % 3 else "pictures",
            change="deleted" if i % 2 else "made",
        )
        for i in range(n)
    ]


# ------------------------------------------------------------------ F9 folder watch
def test_f9_a_burst_of_file_changes_by_one_program_is_a_finding() -> None:
    out = found(Recent(file_changes=changes(120)))
    assert [(f.kind, f.label) for f in out] == [("folder_burst", "new")]
    burst = out[0].file_burst
    assert burst is not None
    assert burst.program_name == "run.exe" and burst.program_path == ODD
    assert burst.count == 120 and burst.made == 60 and burst.deleted == 60
    assert burst.folders == ["documents", "pictures"] and burst.minutes == 1
    # Counts and folders only: nothing in the finding could hold a file's name (R11).
    assert set(burst.model_dump()) == {
        "program_name",
        "program_path",
        "folders",
        "made",
        "deleted",
        "count",
        "started_at",
        "ended_at",
        "minutes",
    }


def test_f9_too_few_spread_out_or_split_between_programs_is_not_a_finding() -> None:
    assert found(Recent(file_changes=changes(99))) == []
    assert found(Recent(file_changes=changes(150, every=2))) == []  # 60 in any 2 minutes
    two = changes(60) + changes(60, path=EDITOR)
    assert found(Recent(file_changes=two)) == []


def test_f9_a_burst_across_two_checks_is_one_burst() -> None:
    events = changes(120)
    first = watch.keep_recent(Recent(), (), events[:50])
    assert found(first) == []
    second = watch.keep_recent(watch.tail(first), (), events[50:])
    out = found(second)
    assert len(out) == 1 and out[0].file_burst is not None and out[0].file_burst.count == 120


def test_f9_the_model_gets_counts_without_when() -> None:
    data = json.loads(facts(found(Recent(file_changes=changes(100)))[0]))
    assert data["kind"] == "folder_burst" and data["file_burst"]["count"] == 100
    assert "started_at" not in data["file_burst"] and "ended_at" not in data["file_burst"]


def test_f9_the_activity_log_gives_file_changes_by_folder_only() -> None:
    out = parse_logs(
        {
            "activity_log": [
                {"kind": "file", "at": "2026-12-11T02:30:00Z", "image": ODD, "folder": "desktop"}
                | {"change": "made"},
                {"kind": "file", "at": "2026-12-11T02:30:01Z", "image": ODD, "folder": "desktop"}
                | {"change": "deleted"},
                {"kind": "file", "at": "2026-12-11T02:30:01Z", "image": ODD, "folder": "music"}
                | {"change": "made"},
                {"kind": "file", "at": "2026-12-11T02:30:01Z", "image": ODD, "folder": "desktop"}
                | {"change": "renamed"},
            ],
            "activity_log_last": "7",
        },
        {},
    )
    assert out.file_changes is not None
    assert [(c.folder, c.change) for c in out.file_changes] == [
        ("desktop", "made"),
        ("desktop", "deleted"),
    ]
    assert set(FileChange.__dataclass_fields__) == {
        "at",
        "program_path",
        "program_name",
        "folder",
        "change",
        "record",  # the log's number for the entry, never what the file is
    }
    # Not read: not "no changes".
    assert parse_logs({"activity_log_error": "access_denied"}, {}).file_changes is None


def test_f9_the_watched_folders_come_from_the_record_and_odd_ones_are_left_out() -> None:
    state = parse_state(
        {
            "on": True,
            "sources": {"sign_ins": "ready", "activity_log": "ready"},
            "folders": {
                "desktop": "C:\\Users\\Sam\\OneDrive\\Desktop",
                "documents": "C:\\Users\\Sam\\%OneDrive%\\Documents",  # not expanded
                "pictures": "\\\\server\\share\\Pictures",  # not on this computer
                "music": "C:\\Users\\Sam\\Music",  # not a watched folder
            },
        }
    )
    assert state.folders == ("desktop",)
    assert parse_state({"on": True, "folders": "C:\\"}).folders == ()


def test_f9_two_changes_alike_but_for_their_log_number_count_twice() -> None:
    (one,) = changes(1)
    twin = one.model_copy(update={"record": 8})
    first = one.model_copy(update={"record": 7})
    # Same time, program, folder and change, but two entries in the log: two changes.
    assert len(watch.keep_recent(Recent(), (), [first, twin]).file_changes) == 2
    # The same entry read twice (a log read again from the last day): one change.
    again = watch.keep_recent(watch.keep_recent(Recent(), (), [first]), (), [first, twin])
    assert len(again.file_changes) == 2
    # Kept from before numbers were read: told apart by all their fields, as before.
    assert len(watch.keep_recent(Recent(), (), [one, one]).file_changes) == 1
    sign_in = SignInEvent(
        at=NOW, logon_type=3, source="192.168.1.9", workstation=None, place="local_network",
        unknown_account=True,
    )  # fmt: skip
    pair = [sign_in.model_copy(update={"record": n}) for n in (41, 42)]
    assert len(watch.keep_recent(Recent(), pair).sign_ins) == 2


def test_f9_a_cleared_log_numbering_again_from_1_keeps_both_entries() -> None:
    (one,) = changes(1)
    before = one.model_copy(update={"record": 5})
    after_clear = one.model_copy(update={"record": 5, "at": one.at + timedelta(minutes=3)})
    kept = watch.keep_recent(watch.keep_recent(Recent(), (), [before]), (), [after_clear])
    assert len(kept.file_changes) == 2


def test_f9_the_logs_give_each_entry_its_number() -> None:
    out = parse_logs(
        {
            "sign_ins": [{"at": "2026-12-11T02:30:00Z", "type": 3, "record": 41}],
            "activity_log": [
                {"kind": "file", "at": "2026-12-11T02:30:00Z", "image": ODD, "folder": "desktop"}
                | {"change": "made", "record": 7},
                {"kind": "file", "at": "2026-12-11T02:30:00Z", "image": ODD, "folder": "desktop"}
                | {"change": "made", "record": True},  # not a number: none kept
                {"kind": "file", "at": "2026-12-11T02:30:00Z", "image": ODD, "folder": "desktop"}
                | {"change": "made", "record": -3},
            ],
        },
        {},
    )
    assert out.sign_ins is not None and [s.record for s in out.sign_ins] == [41]
    assert out.file_changes is not None
    assert [c.record for c in out.file_changes] == [7, None, None]
    logs_script = LOGS_SCRIPT.read_text(encoding="ascii")
    assert logs_script.count("record = [long]$e.RecordId") == 2  # sign-ins and file changes


READY = {"sign_ins": "ready", "activity_log": "ready"}
OURS = {"installed": True}


@pytest.mark.parametrize(
    ("record", "off"),
    [
        # Switched on before AIOS watched folders: off and on again adds them.
        ({"sources": READY, "sysmon": OURS}, "update"),
        # The activity log is not read: no folder can be.
        ({"sources": {**READY, "activity_log": "failed"}, "sysmon": OURS, "folders": {}},
         "not_read"),
        # The organisation's Sysmon: AIOS reads it and adds no folders to it.
        ({"sources": READY, "sysmon": {"installed": False}, "folders": {}}, "company"),
        ({"sources": READY, "sysmon": OURS, "folders": {"desktop": "C:\\Users\\Sam\\Desktop"}},
         None),
    ],
)  # fmt: skip
def test_f9_the_card_can_say_why_no_folder_is_watched(record: dict, off: str | None) -> None:
    assert parse_state({"on": True, **record}).folders_off == off


def test_f9_folders_whose_place_could_not_be_read_are_named() -> None:
    state = parse_state(
        {
            "on": True,
            "sources": READY,
            "sysmon": OURS,
            "folders": {"desktop": "C:\\Users\\Sam\\Desktop"},
            "folders_unread": ["pictures", "documents", "music", 3],
        }
    )
    assert state.folders == ("desktop",)
    assert state.folders_unread == ("documents", "pictures")  # in order, odd entries left out
    assert parse_state({"on": True, "folders_unread": "pictures"}).folders_unread == ()


def test_f9_the_folders_are_found_with_the_persons_own_names_and_kept_only_when_watched() -> None:
    admin = ADMIN_SCRIPT.read_text(encoding="ascii")
    # %HOMEDRIVE%, %OneDrive% and the like: the person's values, read by SID, not the
    # administrator's that this script runs as.
    assert '"$UserSid\\$sub"' in admin
    assert "'Volatile Environment', 'Environment'" in admin
    # A folder whose place is still unknown is named, not dropped without a word.
    assert "$out.unread += $pair[0]" in admin and "$r.folders_unread" in admin
    assert "foreach ($k in @($r.folders_unread))" in admin  # checked when the record is read
    # Kept in the record only after AIOS's own Sysmon settings, which name them, are in place.
    on = admin[admin.index("function TurnOn") : admin.index("function TurnOff")]
    assert on.index('if ($installed -ne 0) { throw "sysmon" }') < on.index(
        "$r.folders = $folders.found"
    )
    assert on.count("$r.folders = ") == 1


def test_f9_only_folders_inside_the_persons_own_folder_are_watched() -> None:
    """Desktop, Documents and Pictures come from the person's own settings, which any program
    they run can change: one pointing at C:\\Users or C:\\Windows is not watched. Their own
    folder comes from the list only administrators can change."""
    admin = ADMIN_SCRIPT.read_text(encoding="ascii")
    inside = admin[admin.index("function InProfile") : admin.index("function UserNames")]
    assert "[System.IO.Path]::GetFullPath($path)" in inside  # "..\\.." resolved first
    assert "$full.StartsWith($root + '\\', [System.StringComparison]::OrdinalIgnoreCase)" in inside
    assert "$full.Length -gt $root.Length + 1" in inside  # not the person's folder itself
    own = admin[admin.index("function ProfileOf") : admin.index("function InProfile")]
    assert "ProfileList\\$sid" in own and "'ProfileImagePath'" in own
    folders = admin[admin.index("function Folders") : admin.index("function SysmonConfig")]
    assert "$own = ProfileOf $UserSid" in folders and "if (InProfile $path $own)" in folders
    # A record naming a folder outside the person's own folder is refused.
    load = admin[admin.index("function LoadRecord") : admin.index("function ChannelAccess")]
    assert "$own = ProfileOf ([string]$r.user)" in load
    assert "($own -and -not (InProfile ([string]$p.Value) $own))" in load


def test_f9_the_scripts_find_the_folders_once_and_never_pass_a_file_name() -> None:
    admin = ADMIN_SCRIPT.read_text(encoding="ascii")
    # From the person's own settings, by SID: OneDrive may have moved the folders.
    assert "User Shell Folders" in admin and "ProfileList" in admin
    for name in ("'Desktop'", "'Personal'", "'My Pictures'"):
        assert name in admin
    # The settings with the folders are a new file only administrators can change, removed after.
    assert "'CreateNew'" in admin and "Remove-Item -LiteralPath $config" in admin
    # A record whose folders AIOS would not have written is refused.
    assert "$p.Name -notin $folderKinds" in admin
    logs_script = LOGS_SCRIPT.read_text(encoding="ascii")
    assert "folder = $where" in logs_script
    assert "TargetFilename" in logs_script and "file = " not in logs_script.lower()


def test_r11_the_shipped_settings_log_no_file_and_no_program_start() -> None:
    xml = ADMIN_SCRIPT.with_name("network-sysmon.xml").read_text(encoding="ascii")
    # As shipped, file events have no folder: nothing is logged until the script adds the three.
    assert '<RuleGroup name="aios-folders"' in xml
    assert "TargetFilename" not in xml
    # Deleting a file is noted (26), never copied (23); no process creation (1) at all (arbaz07).
    for off in ("FileDelete", "ProcessCreate", "FileCreateStreamHash", "ClipboardChange"):
        assert f'<{off} onmatch="include" />' in xml, off


# ------------------------------------------------------------------ F10 known attack patterns
def contact(path: str | None, address: str, port: int = 443) -> Contact:
    name = path.rsplit("\\", 1)[-1] if path else "unknown"
    return Contact(NOW, path, name, address, port, "internet")


def lookup(path: str, name: str) -> Lookup:
    return Lookup(NOW, path, path.rsplit("\\", 1)[-1], name, ())


def groups(
    contacts: Sequence[Contact] = (),
    lookups: Sequence[Lookup] = (),
    names: Sequence[str] = (),
) -> list[str]:
    return [m.check.group for m in match_patterns(CHECKS, contacts, lookups, lambda c: names)]


def test_f10_the_seven_checks_ship_with_their_authors_and_licence() -> None:
    assert {c.group for c in CHECKS} == set(known_patterns.GROUPS)
    assert all(
        c.author and c.title and c.url.startswith("https://github.com/SigmaHQ/") for c in CHECKS
    )
    data = json.loads(PATTERNS.read_text(encoding="utf-8"))
    assert data["licence"] == "DRL-1.1"
    assert (ROOT / "licenses/third-party/SigmaHQ-DRL-1.1.txt").is_file()
    spec = (ROOT / "build/backend/backend.spec").read_text(encoding="utf-8")
    assert '"platforms/windows/*.json"' in spec


def test_f10_the_checks_are_what_the_reviewed_rules_make() -> None:
    """The file is made from the rules at build time (B7): a hand edit, or a rule changed
    without making it again, fails here as in CI."""
    path = ROOT / "tools/sigma/gen_known_patterns.py"
    spec = importlib.util.spec_from_file_location("gen_known_patterns", path)
    assert spec is not None and spec.loader is not None
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert gen.build() == PATTERNS.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("event", "group"),
    [
        (lookup("C:\\Users\\Sam\\AppData\\Local\\Temp\\a.exe", "net.anydesk.com"), "remote_access"),
        (lookup(EDITOR, "userstorage.mega.co.nz"), "file_sharing"),
        (lookup(EDITOR, "x.anonfiles.com"), "file_sharing"),
        (lookup(EDITOR, "abcdef.onion"), "tor"),
        (contact("C:\\Windows\\System32\\certutil.exe", "203.0.113.7"), "windows_tool"),
        (contact("C:\\Windows\\System32\\cmstp.exe", "203.0.113.7", 8080), "windows_tool"),
        (contact(ODD, "203.0.113.7"), "odd_folder"),
        (contact("C:\\Users\\Sam\\Downloads\\tool.exe", "203.0.113.7", 3389), "remote_desktop"),
    ],
)
def test_f10_each_check_flags_what_it_is_for(event: Contact | Lookup, group: str) -> None:
    found_groups = groups([event]) if isinstance(event, Contact) else groups(lookups=[event])
    assert group in found_groups


def test_f10_the_checks_leave_ordinary_use_alone() -> None:
    edge = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
    assert groups(lookups=[lookup(edge, "net.anydesk.com")]) == []  # a browser visiting the site
    assert groups(lookups=[lookup(EDITOR, "example.com")]) == []
    assert groups([contact(EDITOR, "203.0.113.7")]) == []
    # Windows' own Remote Desktop, in any case.
    assert groups([contact("c:\\windows\\system32\\MSTSC.EXE", "203.0.113.7", 3389)]) == []
    # certutil to a port the rule does not name; cmstp inside the network.
    assert groups([contact("C:\\Windows\\System32\\certutil.exe", "203.0.113.7", 8080)]) == []
    assert groups([contact("C:\\Windows\\System32\\cmstp.exe", "10.0.0.5")]) == []
    # A program in an odd folder fetching from a site the rule leaves to another rule.
    assert groups([contact(ODD, "203.0.113.7")], names=["raw.githubusercontent.com"]) == []


def test_f10_a_mining_pool_is_known_by_the_name_the_program_looked_up() -> None:
    """Sysmon makes no lookups of its own (R3): a connection's name is the one the same
    program looked up that gave its address."""
    pool = contact(EDITOR, "203.0.113.7", 3333)
    assert groups([pool]) == []
    assert groups([pool], names=["pool.supportxmr.com"]) == ["mining"]


def test_f10_one_finding_per_rule_and_program_naming_the_author() -> None:
    matches = match_patterns(
        CHECKS, [contact(ODD, "203.0.113.7"), contact(ODD, "203.0.113.8")], [], lambda c: []
    )
    out, fresh = watch.pattern_findings(matches, [])
    assert fresh and len(out) == 1
    pattern = out[0].pattern
    assert out[0].kind == "known_pattern" and pattern is not None
    assert pattern.group == "odd_folder" and pattern.count == 2 and pattern.address == "203.0.113.7"
    assert "Florian Roth" in pattern.author
    again, fresh = watch.pattern_findings(matches[:1], out)
    assert not fresh and again[0].pattern is not None and again[0].pattern.count == 3
    # Kept 14 days after it was last matched, like the other findings from the logs.
    assert watch.log_findings(Recent(), again, NOW + timedelta(days=15))[0] == []
    data = json.loads(facts(again[0]))
    assert "url" not in data["pattern"] and data["pattern"]["author"] == pattern.author


# ------------------------------------------------------------------ through the API
class PatternLogs(FakeLogs):
    def known_patterns(self, contacts, lookups, names):  # type: ignore[no-untyped-def]
        return match_patterns(CHECKS, contacts, lookups, names)


@pytest.fixture
def logs() -> FakeLogs:  # noqa: F811 (the fixture of the v2 tests, with the real checks)
    return PatternLogs()


def test_f9_f10_findings_come_with_the_checks(client: TestClient, logs: FakeLogs) -> None:  # noqa: F811
    client.post("/skills/network-security")
    wait(client, lambda s: s["last_check"] is not None)
    at = just_now()
    logs.reading = LogReading(
        (),
        (replace(contact("C:\\Users\\Sam\\Downloads\\tool.exe", "203.0.113.7", 3389), at=at),),
        (),
        {"activity_log": "300"},
        file_changes=tuple(
            FileChange(at + (e.at - NOW), e.program_path, e.program_name, e.folder, e.change)
            for e in changes(110)
        ),
    )
    client.post("/network-security/admin", json={"on": True})
    state = wait(client, lambda s: idle(s) and len(s["findings"]) >= 2)
    kinds = {f["kind"]: f for f in state["findings"]}
    assert set(kinds) >= {"folder_burst", "known_pattern"}
    assert kinds["folder_burst"]["file_burst"]["count"] == 110
    assert kinds["known_pattern"]["pattern"]["group"] == "remote_desktop"
    assert kinds["known_pattern"]["pattern"]["author"] == "Markus Neis"
