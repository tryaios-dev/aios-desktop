# ADR 0020 — Network security version 2: administrator mode and Windows' own logs

**Status:** proposed · **Date:** 2026-12-11

**Context.** Version 1 (ADR 0018) shows what is happening on a computer right now, as a standard
user. The version 2 proposal (2 December 2026: F6–F11, R1–R11, B5–B8, delivery steps 1–5) keeps
watch over time: each program's history (F6), bursts of failed sign-ins (F7), knocks on closed
doors (F8), folder watch (F9), community rules (F10) and App X-ray (F11, version 2.1). It needs one
administrator approval, and AIOS still sends nothing out. This change builds the first part of
version 2.0 on top of version 1: administrator mode, the collector reading Windows' own logs, F6
and F7. F8 is left out for now (below). F9 and F10 build on the same Sysmon source and come next;
F11 waits for the skills sandbox.

**Decision.**
- **One approval, a few listed changes (R2, D2).** "Switch on" runs
  `aios_common/platforms/windows/network-admin.ps1` once, elevated through Windows' own prompt
  (`ShellExecuteEx` "runas"; declining changes nothing). It makes only these changes, writing each
  one down with what was there before, in the registry under
  `HKLM\SOFTWARE\AIOS\NetworkSecurity` (value `Changes`):
  1. Failed sign-ins are audited, if that is off (it is on by default). A setting Windows words in
     another language is left as it is, never guessed.
  2. The person's account gets read access to the Security log (one entry added to the log's
     access list, the list before kept).
  3. Windows 11's built-in Sysmon is switched on with AIOS's settings
     (`network-sysmon.xml`, after sysmon-modular, MIT): connections and name lookups only, no
     lookups of its own, and (ADR 0021) files made or deleted in the person's Desktop, Documents
     and Pictures only. If any Sysmon runs already (the company's), it is
     only read, never changed or removed. A Windows without it says "not in this version".
  4. The person's account gets read access to Sysmon's log.
- **The record only administrators can make.** A normal user cannot make a key under
  `HKLM\SOFTWARE`, so no program running as the person can plant or change the record (in
  `%ProgramData%` any program could make the folder first). The key gets its own access list
  (administrators and Windows change it, everyone reads it, nothing inherited), and the script
  refuses a record whose key someone else owns or can change, and one holding anything AIOS does
  not write: logs other than these two, an audit setting it would not have changed, an account
  that is not a SID. Refused means nothing is done.
- **The person is named by SID.** The prompt may be answered with another account's password; the
  elevated script then runs as that account. The backend passes the person's SID (from its own
  token), and read access goes to that SID: a local or domain account (`S-1-5-21-…`) or a
  Microsoft Entra ID account (`S-1-12-1-…`).
- **Nothing of ours as administrator (R9).** The script ends when the changes are made: no
  service, task or driver. The collector reads the logs as the person, through
  `network-logs.ps1` (Security 4625; Sysmon 3 and 22, from the record after the last one checked,
  up to the newest record when the read began). Where the next read starts is the newest record
  checked, whether or not it matched: kept at the last match, a log with no failed sign-ins for a
  while would fill past it and every check would say entries were lost.
  A cleared log numbers its records from 1 again: when its newest record is below where AIOS
  read up to, or the record with that number was written at another time than the one AIOS read
  (cleared, and filled past it before the next check), it is read again from the last day, so
  reading never stops unseen. A log that filled up and overwrote records AIOS had not read yet is
  read from its oldest record, and the check lists that log under "Could not check" (some
  entries were deleted before AIOS read them).
  The scripts run with `-File` and
  `-ExecutionPolicy Bypass`, like version 1's (AllSigned would ask whether to trust the publisher,
  which a non-interactive run cannot answer). A program that could change the script on the disk
  already runs as the person and could ask for the same prompt itself, so the approval adds no way
  in; the release build signs the scripts with the app.
  The install is per person, so the scripts sit in a folder the person (and any program they run)
  can change, and Windows' prompt names "Windows PowerShell", not AIOS. A changed script would run
  as administrator once the person approves. A per-machine install, or a signed helper that runs
  elevated in place of the script, would close this; until then the prompt is only as safe as the
  person's own account.
- **Switching off puts back only what AIOS changed (R7).** It reads the record and reverses it:
  AIOS's own entry comes out of a log's access list (nothing is ever added back), auditing goes
  back to what it was, Sysmon is removed only if AIOS installed it and still runs with AIOS's
  settings (a hash of the rules its driver keeps), so a Sysmon a company set up or changed later
  stays. No log is cleared. Each command's exit code is checked: if one fails, switching off
  fails and the record stays, so switching off again finishes the job. Only then does AIOS's own
  key, with the record, go.
  Switching off is always offered, also after the skill is removed, because Windows' changes stay
  until it is.
- **Fixed checks, no AI (B7, R10).** In `apps/network_security/watch.py`, fixed in the code:
  - `failed_sign_ins`: 10 or more failed sign-ins from one place within 10 minutes, tried from
    another computer (network, clear-text network, Remote Desktop). A wrong PIN at this computer
    says nothing about where it came from and is not a finding.
  The last 10 minutes of the log are read again with the next check, so a burst across two checks is
  one burst. A finding keeps the busiest stretch from its place; a later stretch marks it new
  again. These findings stay 14 days after the stretch ended.
- **History (F6).** For each program, where it connected on each of the last 14 days, how often
  at night, and the site names it looked up. From the activity log when it can be read (every
  connection); otherwise from the checks every 15 minutes. Multicast and broadcast addresses are
  left out: devices send those to everyone on the network. Kept in the same encrypted file as
  version 1, so never in backups.
- **F8 (knocks on closed doors) is left out for now.** Run on Windows 11 (build 26300), neither
  source works within R7:
  - The firewall's log file writes few of the attempts: a port scan from another computer showed
    only ports 135 and 139, because Windows drops the rest without a log line. The firewall
    service also puts back its own access list on the file at every restart, so the person can no
    longer read it.
  - Auditing dropped packets (event 5152) records every attempt, but in the Security log: about
    50 entries every 5 minutes on an idle computer, about 14,000 a day at about 1 KB each. The
    Security log is 20 MB by default and overwrites its oldest entries, so within a day or two
    failed sign-ins and any company audit history would be pushed out.
  Decided with `arbaz07`: ship F6 and F7, and bring F8 back with a source that leaves the logs
  alone. Administrator mode therefore does not touch the firewall.
- **People are not watched (R11).** No account name is read or kept: a failed sign-in keeps how it
  was tried, from where, the name the other computer gave itself, and whether the name typed is an
  account here. Nothing about files is kept (ADR 0021: counts only, for three folders).
- **Words.** The backend sends codes and data; the UI words them (`features/network-security/`),
  and Windows' names are in `lib/platform/`. The model gets a burst's count and length, not when
  it was.

**Consequences.**
- The approval is the only moment anything runs as administrator; the screen lists the changes
  before the button.
- Read access to the Security log is given to the person's account, so while administrator mode
  is on every program the person runs can read that log too, not only AIOS. Windows has no way
  to give it to one program. Switching off takes it back. The screen says so, in the list of
  changes before the approval and while it is on.
- Group policy may manage a log's access list or audit policy and put it back; the log then shows
  under "Could not check" with its reason (R6).
- Run on a Windows 11 VM (step 1 of the proposal): build 26300 has built-in Sysmon, it installs
  without a restart, the access entries are enough to read both logs as the person, and switching
  off put every setting back as it was.
- F9 (folder watch) and F10 (known warning signs) are in ADR 0021.

**The proposal's decisions (D1–D4), as built.**
- **D1, scope of version 2.0:** monitor and detect on this computer, F6 to F10. F8 is left out
  (above, `arbaz07`, 2026-12-11). F9 watches fixed folders and F10 starts with the rules Sysmon 3
  and 22 can feed (ADR 0021, `arbaz07`, 2026-12-14).
- **D2, administrator mode:** one approval, the four listed changes, no privileged service of
  ours.
- **D3, App X-ray as version 2.1:** not in this change. It waits for the skills sandbox.
- **D4, licence rule:** what ships is permissive. Sysmon settings after sysmon-modular (MIT),
  SigmaHQ rules (Detection Rule License 1.1, author kept with each rule and finding). pySigma
  (LGPL-2.1) runs only at build time to turn the rules into checks and does not ship. No GPL code
  inside AIOS, no AGPL. Licence texts are in `licenses/third-party/`.

**Step 1 of the proposal (feasibility), on a Windows 11 VM (build 26300, 8 GB, 4 cores).**

| What step 1 asks | Result |
|---|---|
| What Sysmon, the sign-in log and the firewall log give for F6–F10 | Sysmon 3 and 22: connections and site names per program (F6, F10). Edge looks up names itself, so its site names are missing. Security 4625: failed sign-ins with type and address (F7). Sysmon 11 and 26: files made and deleted in chosen folders (F9). Firewall log: unusable for F8 (above). |
| One approval lets the collector read all logs, and what else that access opens | Yes, as the person. The access is the account's, so every program the person runs can read the Security log and the activity log too, including the activity log's file names. The screen says so. |
| Sysmon makes no lookups of its own | Its DNS lookup is off in AIOS's settings (`sysmon -c`: "DNS lookup: disabled"). |
| Switching off puts back only what AIOS changed | Yes. Auditing, both access lists and Sysmon are put back, the record and the temporary settings are gone, and a cleared Security log is read again. Off took seconds, except once about 3 minutes in `sysmon -u`. Not run on the VM: a company Sysmon (left alone by code, by comparing its rules to the hash AIOS recorded) and logging managed by group policy (shows under "Could not check"). |
| Load and log size on an 8 GB computer | Not measured as a separate run. For F8, Security 5152 gave about 10 entries a minute when idle (about 14,000 a day, about 1 KB each) against a 20 MB Security log, which is why F8 was left out. |

**Still not possible, and the screen says so** ("What this skill does not do", `words.ts`): it is
not antivirus; it blocks nothing; it checks at intervals; it does not read what programs send
(most of it is encrypted); it sees only this computer, not other devices; and a harmful program
running as administrator can switch off or clear the logs administrator mode reads.

**Before company computers or a pilot.** R11's legal notice is for company computers. AIOS is for
personal use for now, so it is not shown yet. A signed helper or a per-machine install (above) is
needed before any pilot.

**Where.** `packages/py/aios-common/src/aios_common/platforms/network_logs.py`,
`windows/network_logs.py`, `network-admin.ps1`, `network-logs.ps1`, `network-sysmon.xml`;
`services/backend/aios_backend/apps/network_security/watch.py` and `service.py`;
`apps/ui/src/features/network-security/AdminCard.tsx`, `HistorySection.tsx`, `view.ts`; tests in
`services/backend/tests/test_network_security_v2.py` and
`apps/ui/src/features/network-security/view.test.ts`.
