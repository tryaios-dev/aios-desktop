# ADR 0020 — Network security version 2: administrator mode and Windows' own logs

**Status:** proposed · **Date:** 2026-12-11

**Context.** Version 1 (ADR 0018) shows what is happening on a computer right now, as a standard
user. The version 2 proposal (2 December 2026: F6–F11, R1–R11, B5–B8, delivery steps 1–5) keeps
watch over time: each program's history (F6), bursts of failed sign-ins (F7), knocks on closed
doors (F8), folder watch (F9), community rules (F10) and App X-ray (F11, version 2.1). It needs one
administrator approval, and AIOS still sends nothing out. This change builds the first part of
version 2.0 on top of version 1: administrator mode, the collector reading Windows' own logs, and
F6, F7 and F8. F9 and F10 build on the same Sysmon source and come next; F11 waits for the skills
sandbox.

**Decision.**
- **One approval, a few listed changes (R2, D2).** "Switch on" runs
  `aios_common/platforms/network-admin.ps1` once, elevated through Windows' own prompt
  (`ShellExecuteEx` "runas"; declining changes nothing). It makes only these changes, writing each
  one down with what was there before, in `%ProgramData%\AIOS\network-security\changes.json`
  (administrators change it, the person reads it):
  1. Windows Firewall logs blocked connections, into AIOS's own folder in ProgramData (the firewall
     service may write there, the person may read). A company policy that sets firewall logging
     wins: that log is the company's and is left alone ("managed").
  2. Failed sign-ins are audited, if that is off (it is on by default). A setting Windows words in
     another language is left as it is, never guessed.
  3. The person's account gets read access to the Security log (one entry added to the log's
     access list, the list before kept).
  4. Windows 11's built-in Sysmon is switched on with AIOS's settings
     (`network-sysmon.xml`, after sysmon-modular, MIT): connections and name lookups only, no
     lookups of its own, nothing about files. If any Sysmon runs already (the company's), it is
     only read, never changed or removed. A Windows without it says "not in this version".
  5. The person's account gets read access to Sysmon's log.
- **The person is named by SID.** The prompt may be answered with another account's password; the
  elevated script then runs as that account. The backend passes the person's SID (from its own
  token), and read access goes to that SID.
- **Nothing of ours as administrator (R9).** The script ends when the changes are made: no
  service, task or driver. The collector reads the logs as the person, through
  `network-logs.ps1` (Security 4625; Sysmon 3 and 22, from the record after the last one read) and
  straight from the firewall's log file (from the byte after the last one read; Windows' `.old`
  file is read on when it starts a new one). The scripts run with `-File` and
  `-ExecutionPolicy Bypass`, like version 1's (AllSigned would ask whether to trust the publisher,
  which a non-interactive run cannot answer). A program that could change the script on the disk
  already runs as the person and could ask for the same prompt itself, so the approval adds no way
  in; the release build signs the scripts with the app.
- **Switching off puts back only what AIOS changed (R7).** It reads the record and reverses it: a
  log's access list goes back only if nobody changed it since (otherwise only AIOS's entry comes
  out), auditing and firewall logging go back to what they were, Sysmon is removed only if AIOS
  installed it. No log is cleared. AIOS's own folder goes, with the firewall log AIOS asked for.
  Switching off is always offered, also after the skill is removed, because Windows' changes stay
  until it is.
- **Fixed checks, no AI (B7, R10).** In `apps/network_security/watch.py`, fixed in the code:
  - `failed_sign_ins`: 10 or more failed sign-ins from one place within 10 minutes, tried from
    another computer (network, clear-text network, Remote Desktop). A wrong PIN at this computer
    says nothing about where it came from and is not a finding.
  - `port_scan`: one place tried 10 or more different closed ports within a minute.
  - `blocked_knocks`: one place blocked 20 or more times within 10 minutes, not a port scan.
  Broadcast and multicast are left out of the firewall's log: devices send those to everyone. The
  last 10 minutes of each log are read again with the next check, so a burst across two checks is
  one burst. A finding keeps the busiest stretch from its place; a later stretch marks it new
  again. These findings stay 14 days after the stretch ended.
- **History (F6).** For each program, where it connected on each of the last 14 days, how often
  at night, and the site names it looked up. From the activity log when it can be read (every
  connection); otherwise from the checks every 15 minutes. Kept in the same encrypted file as
  version 1, so never in backups.
- **People are not watched (R11).** No account name is read or kept: a failed sign-in keeps how it
  was tried, from where, the name the other computer gave itself, and whether the name typed is an
  account here. Nothing about files is logged.
- **Words.** The backend sends codes and data; the UI words them (`features/network-security/`),
  and Windows' names are in `lib/platform.ts`. The model gets a burst's count and length, not when
  it was.

**Consequences.**
- The approval is the only moment anything runs as administrator; the screen lists the changes
  before the button.
- Group policy may manage a log's access list or audit policy and put it back; the log then shows
  under "Could not check" with its reason (R6).
- What a real Windows 11 does is step 1 of the proposal, run on the VM: whether its build has
  built-in Sysmon, whether Sysmon installs without a restart, whether the firewall writes to the new
  folder without one, whether the log access entry is enough, and the load and log sizes on an 8 GB
  computer.
- F9 (folder watch) needs Sysmon's file events for chosen folders, and a change of folders needs a
  new approval: designed with F10 in the next part.

**Where.** `packages/py/aios-common/src/aios_common/platforms/network_logs.py`,
`windows_network_logs.py`, `network-admin.ps1`, `network-logs.ps1`, `network-sysmon.xml`;
`services/backend/aios_backend/apps/network_security/watch.py` and `service.py`;
`apps/ui/src/features/network-security/AdminCard.tsx`, `HistorySection.tsx`, `view.ts`; tests in
`services/backend/tests/test_network_security_v2.py` and
`apps/ui/src/features/network-security/view.test.ts`.
