# ADR 0018 — Network security: a read-only skill with findings of its own

**Status:** proposed · **Date:** 2026-12-04

**Context.** The design prototype (v0.9.4, "Network security", brief F1–F5 and R1–R8) adds a skill
that shows what on this computer talks to the internet, what listens on the network and what has
changed, explains each finding with the local model and gives the steps to fix it. It is the first
skill that is not an instruction to the AI: it reads the computer on its own clock and keeps what
it found. The prototype simulates everything; its handover lists the open points (NS1–NS22).

**Decision.**
- **Reading, behind the platform layer.** `aios_common.platforms.network` reads TCP connections
  and listening ports with psutil (no administrator rights). `windows.network` adds, in one
  Windows PowerShell run per check, the publisher of each program (`Get-AuthenticodeSignature`;
  for a file that is not signed itself, inside a Store or Windows package in the folders Windows
  keeps them in, the package's publisher as the app names it, `Get-AppxPackage`), Windows Firewall
  per kind of network as in force (`Get-NetFirewallProfile`, active store), the kind of each
  network connected now (`Get-NetConnectionProfile`), other makers' firewalls that Windows
  Security reports as on, and shared folders with who can open the share and the files. Program
  paths go to PowerShell on its input, never in the command. Accounts are matched by SID. What
  could not be read is `null` with a reason code, never a guess (R6). UDP is not read: a UDP
  socket does not say where it talks to; the screen's limits say so.
- **Rules make the findings; the model only explains.** Version 1 compares with the last check
  only; for a part that check could not read, with the last check that did read it, and that
  part's findings stay as they were until it is read again (their last seen time does not move, so
  they still go after 14 days). A publisher that could not be read keeps the finding it had. Five
  rules: a program that names no publisher (or whose signature does not check out) connected since
  the last check (at the first check, any that is connected); remote-access ports (file sharing,
  Remote Desktop, SSH, VNC, remote management) or a program with no publisher listening on the
  network; Windows Firewall off for the kind of network connected now, with no other firewall on
  ("Changed" if it was on at the last check; the other kinds show on or off with no finding, and
  if the kind connected could not be read, every kind that is off counts); a folder shared since
  the last check; a shared folder whose permissions could not be read. A publisher that could not
  be read is not a finding. A finding keeps its label while what it is about is still seen (NS12).
- **Kept in its own encrypted file, not in chats.db.** `network-security.bin` next to chats.db,
  AES-256-GCM, with its own key in the OS key store and not in the Recovery Package. Backups copy
  chats.db, so they never hold a finding (R7). Deleting the findings deletes the file and its key.
  Everything older than 14 days is deleted, also while the skill is off. "First seen" older than
  14 days shows as "14 days ago or more".
- **The backend sends codes and data, the UI writes the words.** A finding is a rule (`kind`), a
  label and the facts it is about. Every sentence, step and OS name is in
  `apps/ui/src/features/network-security/` and `apps/ui/src/lib/platform.ts`, so nothing that reads
  like content is built in the backend, and a program's name reaches the model as data.
- **Explanations: the default local model, outside any conversation.** The finding's facts go to
  the model as JSON with an instruction never to follow text inside them. An explanation holds the
  one-answer-at-a-time lock, so it waits for chat and chat waits for it. It records no evidence
  event, like the background document notes (`digests.py`), and as the brief asks ("findings and
  checks never appear in Activity").
- **Activity** records `skill_turned_on`, `skill_turned_off` (only for skills with a screen of
  their own) and `skill_findings_deleted`, with the skill's id and version: never a finding or a
  count (NS3).
- **Checks** run every 15 minutes while the skill is added and on, at once when it is switched on
  (NS17), and "Check again" runs a whole check (NS16). Switching off or removing stops a check or
  an explanation under way within a second; nothing it read or wrote is kept. Explaining needs the
  skill added and on.

**Consequences.**
- No administrator rights and no prompt: who can open a share is usually "Could not check".
- A program that is connected only between two checks is missed (R8, said on the screen).
- At the first check (after adding the skill, or after deleting the findings) every connected
  program with no publisher is flagged, since one already running is the one most worth a look.
  After that, only programs that newly connect are.
- CI tests the rules, the store and the API with a fake reader, the parser of PowerShell's answer,
  and, on the Windows runner, the real script (publishers, firewall and shares come back). What a
  real computer shows, such as Store apps and changed firewall or shares, is tested on a Windows VM.
- The script ships as a file (`aios_common/platforms/windows/network-check.ps1`) run with `-File`, not as
  an encoded command, which endpoint security tools often flag. Until the app is signed it needs
  `-ExecutionPolicy Bypass`, and where a company policy allows only signed scripts it does not run:
  publishers, firewall and shares are then "Could not check". The release build signs it with the
  `.exe` files (`build/platforms/windows/signing/sign.ps1`, checked by `verify-signatures.ps1`); Bypass then goes.

**Where.** `packages/py/aios-common/src/aios_common/platforms/network.py`, `platforms/windows/network.py`;
`services/backend/aios_backend/apps/network_security/`; `apps/ui/src/features/network-security/`,
`apps/ui/src/lib/networkSecurity.ts`; tests in `services/backend/tests/test_network_security.py`
and `apps/ui/src/features/network-security/view.test.ts`.
