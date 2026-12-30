# ADR 0023 — Phones and tablets: a sixth process, the Desktop Connector

**Status:** proposed · **Date:** 2026-12-28

**Context.** The spec "AIOS Mobile and Desktop Connectivity v1.1" adds a phone app that reaches
AIOS on the computer. Today AIOS has five processes and every server listens on 127.0.0.1 only
(process-ipc v1, IPC-01 and IPC-21). The outbound list has HTTPS flows only (network-allowlist
v1). MOB-ARC-06 asks that the process contract, the network allowlist and a decision record are
changed and reviewed before any connector code is merged. This is that record.

Part E of the spec asks for a prototype first. It ran on 24–27 December 2026 on a Windows 11
laptop and an Android 12 phone (arm64), on the phone's hotspot, with synthetic content only:

| Check | Result |
| --- | --- |
| VAL-01 phone reaches the computer | 60 of 60 in three runs, all direct, median 24–30 ms; first words of an answer in about 0.27 s; computer to phone 20 of 20 |
| VAL-02 the link on a real Android phone | source build: 48, 50 and 49 of 50, no crash, 21 screen rotations; the 3 time-outs came while the phone froze the app in the background. Published Maven package: 50 of 50 |
| VAL-03, VAL-15 connector on Windows | starts in 533 ms, ends 21 ms after its parent, 34 MB; a scan finds only the link socket |
| VAL-04 pairing | 3 pairings with matching six-digit codes; a wrong secret refused 3 times, then the window closed |
| VAL-05 no internet (partial) | mobile data off: questions and 20 of 20 connections worked |
| VAL-09 Windows firewall | inbound was blocked silently, with no prompt; one rule added with administrator approval fixed it |
| VAL-11 lock and remove | lock cut an answer in 32 ms, remove in 86 ms; later connections refused and recorded |
| VAL-13 nothing extra in the build | our source builds contain no port-mapping code; the published packages do (Windows DLL and Maven both). A capture at the computer shows no publisher DNS and no NAT-PMP or PCP |
| VAL-14 local-only capture | **finding**: the link also tried the phone's mobile-data address (840 packets to 10.90.x.x) |

**Decision.**
- **A sixth process (process-ipc v2).** `connector.exe`, started by the backend only while phone
  access is on, in the backend's Job Object, with its own token `derive(T, connector)`. That token
  opens only `/device/v1/` and `/connector/v1/`. `T` is refused there. The connector holds the
  one socket the network can reach, a QUIC socket, and no HTTP server. It reads its own link key
  from the system keystore, so the backend never holds it, and the key is not in the Recovery
  Package.
- **Python first (C2).** The connector is a Python package, `services/connector/`, packaged like
  the evidence writer. The prototype connector met every Windows target, so Rust is not needed.
- **The link: iroh, built by us (C4).** iroh 1.7.0 with iroh-ffi 2.0.0, pinned. Built from source
  with a four-line patch that leaves out port mapping (UPnP, NAT-PMP, PCP) and the publisher's
  hosted services, for Windows x64 and Android arm64. The minimal preset, no public relay, no
  publisher DNS. We do not use the published PyPI or Maven packages: both still contain the
  port-mapping code (VAL-13). The build lives in `build/iroh/` with the patch, the pinned commit
  and a check that fails if port-mapping symbols come back.
- **The firewall on Windows (VAL-09).** AIOS installs per user without administrator rights (C7),
  so the installer cannot add a rule. Instead, the first time the user switches on phone access,
  AIOS explains it and asks Windows for administrator approval once (the ADR 0020 pattern,
  `ShellExecuteEx` "runas"). It adds exactly one inbound rule: program `connector.exe`, UDP,
  remote address LocalSubnet, all profiles. It is removed when phone access is switched off for
  good or AIOS is uninstalled. Declining changes nothing; the page then says the phone can
  connect only through remote access. The script is in `aios_common/platforms/` (Windows only);
  the macOS and Linux wording follows C7.
- **Local-only means on-link (VAL-14, MOB-CONN-02).** With remote access off, the connector uses
  only addresses in the subnet of one of the computer's own interfaces, and IPv6 link-local. The
  phone offers only its Wi-Fi addresses. A private range alone is not enough: the phone's
  mobile-data address in the prototype was 10.90.x.x. This is network-allowlist v2.
- **Remote access waits for the relay.** The relay's operator and hosts are not named yet
  (MOB-RLY-02). Until they are, the backend sends `remote: false`, the UI does not offer remote
  access, and no relay host is in any list. Same-network use does not depend on it.
  *Added 2026-12-29:* the code is ready for the day a relay is named. The organisation names one
  or two relays in `operator.json` (`phone_relay_urls`, HTTPS DNS names on port 443). Only then
  does the Phones and tablets page offer a second switch, **Remote access** (MOB-CONN-01): off by
  default, never switched on by AIOS, on only after the relay is explained and confirmed. With
  it on, the connector starts again with `remote: true` and the relays (process-ipc v2, IPC-83)
  and uses iroh's custom relay mode with exactly those relays; the phone learns them from
  `hello` over the sealed link (device API v1, DEV-10) and dials through them only when the
  computer is not on its Wi-Fi. Pairing stays on-link. Each phone's path (on this network,
  direct, relay) is reported and shown (MOB-CONN-04). Not verified against a relay: VAL-06, 07,
  13 wait for one.
- **The phone app (C2).** React Native with Expo development builds, in TypeScript, with a Kotlin
  link module around our iroh build. Android first; iOS adds a Swift module later. Keys in the
  Android Keystore. Phone talks to the connector only, in length-prefixed JSON frames of at most
  64 KiB on ALPN `aios/device/1`. The calls are the eleven of C3 and are fixed in a new
  contract, `contracts/device-api/v1`, before the app is written.
- **Order of work.** (1) these contracts and this record, reviewed; (2) the device API contract;
  (3) failing tests for each rule; (4) the backend `apps/devices` package and the connector;
  (5) the Phones and tablets settings page; (6) the Android app.

**Consequences.**
- MVP SR-08 / M-19 ("nothing is reachable from the network") is no longer true while phone access
  is on. The connector is the one stated exception (spec D2). With phone access off, nothing
  changes.
- New security-relevant paths for CODEOWNERS: `services/connector/`, `build/iroh/`,
  `aios_backend/apps/devices/`, `aios_common/platforms/` (firewall script), `contracts/device-api/`.
- A new build step for the iroh library on every target, applied again at each iroh update.
- One administrator approval on Windows for same-network use. A real uninstall removes the rule
  (one more prompt, only if the rule is there); an update keeps it; a silent uninstall leaves it
  pointing at a program that no longer exists.
- Packaging: `pnpm build:connector` builds the iroh wheel (`build/iroh/build.py`) and
  `connector.exe` (`build/pyinstaller/connector.spec`, which checks the wheel's SHA-256 and runs
  `check.py` again). The installer carries it in `resources/connector` on Windows only. The
  release job installs maturin at the version in `build/iroh/manifest.json` (proposed pin, to be
  confirmed on the first release build).
- To run again on the release build before shipping: VAL-13 (no port-mapping code in the shipped
  DLL) and VAL-14 (captures show only on-link addresses with remote access off).
- Not covered yet: remote access and the relay, iOS, macOS and Linux test runs, offline pairing
  and Android network service discovery (VAL-05 rest), VAL-06 to 08, 10, 12, 16 and 17.
