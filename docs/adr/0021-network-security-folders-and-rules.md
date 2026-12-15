# ADR 0021 — Network security version 2: folder watch and known warning signs

**Status:** proposed · **Date:** 2026-12-14

**Context.** ADR 0020 built administrator mode, the collector reading Windows' own logs, each
program's history (F6) and failed sign-ins (F7). The version 2 proposal (2 December 2026) also has
folder watch (F9: unusual bursts of file changes in chosen folders) and community rules (F10: a
reviewed set of SigmaHQ rules, each finding naming the rule's author). `arbaz07` decided both on
14 December 2026:
- F9 watches fixed folders, the person's Desktop, Documents and Pictures, so there is one
  administrator approval, at setup, and no new one when folders change.
- F10 starts with seven checks that work on what Sysmon already logs for F6 (connections, event 3,
  and name lookups, event 22). Program starts (event 1) are not logged: a command line can hold a
  password, and it names the files people open.

**Decision.**
- **The folders, found once (F9).** When administrator mode is switched on, `network-admin.ps1`
  reads the person's Desktop, Documents and Pictures from their own settings (by SID, the
  "User Shell Folders" key), so a folder OneDrive moved is found where it is. Names such as
  `%USERPROFILE%`, `%HOMEDRIVE%` or `%OneDrive%` are filled in with the person's own values (the
  profile list and their environment keys, by SID), never the administrator's the script runs as.
  Each must then be a full local path with nothing Sysmon could read as more, inside the person's
  own folder (`ProfileImagePath` in the profile list, which only administrators can change) and not
  that folder itself. Any program the person runs can change their own settings, so a Desktop set
  to `C:\Users` or `C:\Windows` is never watched. One that fails either check is not watched, and
  the record names it (`folders_unread`) so the card can say so. The record keeps
  the folders (`folders`) only once AIOS's own Sysmon settings, which name them, are installed: with
  the company's Sysmon, or none, no folder is watched and the card says why. A record from before
  folders were watched (no `folders`) makes the card ask for administrator mode to be switched off
  and on again. A record with other folders, or paths outside the person's own folder, is refused like
  any other change AIOS did not write.
- **Sysmon notes file changes there, and nothing else about files.** `network-sysmon.xml` ships
  with an empty `aios-folders` group: as shipped, nothing about files is logged. The script adds
  the three folders ("begin with") to event 11 (a file made or overwritten) and event 26 (a file
  deleted; event 23 would also keep a copy, and stays off), writes the settings as a new file in
  `%SystemRoot%\Temp` (only administrators can change a file there that an administrator made),
  installs Sysmon with it, and deletes it. Opening or reading a file is never logged. A Sysmon the
  company runs is read as it is: its own settings decide what it logs.
- **The collector keeps counts, never names (R11).** `network-logs.ps1` gets the folders from the
  record and turns each file event into which folder it was in and whether the file was made or
  deleted, with the log's record number. Two changes alike in every other field still count
  twice, and one read twice counts once: the same number and time (a cleared log numbers from 1
  again, so the number alone is not enough); the file's name never leaves the script. Sysmon's own log does name the files, as
  Windows keeps it; the approval screen says so.
- **The rule (F9).** `folder_burst`: one program made, overwrote or deleted 100 or more files in
  the watched folders within 2 minutes. The finding keeps the program, the folders, how many were
  made and how many deleted, and when; like failed sign-ins, the last minutes are read again with
  the next check, so a burst across two checks is one burst, and it is kept 14 days. Copying or
  syncing a large folder by hand can do it too: the finding names the program and the person
  decides. Changing a file in place and then renaming it is not seen (Sysmon logs neither).
- **The seven checks (F10).** Thirteen SigmaHQ rules (DRL 1.1), copied unchanged into
  `tools/sigma/rules/` at a pinned revision, grouped as agreed:
  1. a program other than a browser reaches a remote-access service (AnyDesk, TeamViewer, …);
  2. a file-sharing site often used to take files away (MEGA, anonfiles);
  3. a Tor (.onion) address;
  4. a crypto-mining pool;
  5. a Windows tool that normally never goes online (certutil, finger, cmstp, IMEWDBLD,
     AddinUtil, dialer);
  6. a program running from a folder programs are not installed in (Public, Temp, …) connects out;
  7. a program other than Windows' own Remote Desktop opens a Remote Desktop connection.
- **Rules become fixed checks when AIOS is built (B7, R10).** `tools/sigma/gen_known_patterns.py`
  reads each rule with pySigma (LGPL-2.1, a development tool, not shipped) and writes
  `aios_common/platforms/windows-known-patterns.json`: each rule's title, author, link and a tree
  of plain comparisons (equals, starts with, ends with, contains, a number, an address range,
  missing). `known_patterns.py` compares that tree with an event's fields, ignoring case as Sigma
  does. A rule cannot run code, and nothing is fetched while AIOS runs. The generator refuses a
  rule that compares a field AIOS does not read, or a value shape the checks do not know, so a
  rule can never silently stop matching; the one exception (a filter for a Windows Server DNS
  service) is listed with why. CI runs it with `--check`, so the shipped file is always what the
  reviewed rules make.
- **A connection's site name.** Sysmon makes no lookups of its own (R3), so a connection has no
  name; the checks use the names the same program looked up that gave the address (this read's
  lookups and the program's 14-day history). A mining pool reached without a lookup is not seen.
- **Findings (F10).** `known_pattern`: one per rule and program, keeping what it matched first and
  counting the times since; kept 14 days after the last match. Each names the rule and its author,
  as the rules' licence asks of messages based on a match; the model gets the rule's title and
  author, not its link.
- **Words.** The backend sends codes; the UI words them (`features/network-security/view.ts`),
  with the folders' names and what each check looks for in `lib/platform.ts`. No finding calls
  anything an attack or a threat: a check matched something ordinary programs rarely do.

**Consequences.**
- One approval still covers everything; the approval screen lists the file events and says
  Sysmon's log names the files.
- The Sysmon log now holds file names for those three folders while administrator mode is on, as
  Windows keeps any log: readable by the person and administrators, and gone with Sysmon when
  administrator mode is switched off.
- The thresholds (100 files, 2 minutes) and the rule set are a start: the VM run and the first
  weeks of use decide whether they need tuning.
- Updating the rules means copying a newer revision into `tools/sigma/rules/`, reviewing the
  diff, and running the generator; it ships with the next signed release.

**Where.** `tools/sigma/` (rules, generator); `packages/py/aios-common/src/aios_common/platforms/`
`known_patterns.py`, `windows-known-patterns.json`, `network_logs.py`, `windows_network_logs.py`,
`network-admin.ps1`, `network-logs.ps1`, `network-sysmon.xml`;
`services/backend/aios_backend/apps/network_security/watch.py`, `service.py`, `schemas.py`;
`apps/ui/src/features/network-security/view.ts`, `AdminCard.tsx`; `licenses/third-party/SigmaHQ-DRL-1.1.txt`;
tests in `services/backend/tests/test_network_security_f9_f10.py` and
`apps/ui/src/features/network-security/view.test.ts`.
