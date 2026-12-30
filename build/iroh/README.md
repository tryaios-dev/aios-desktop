# Link library: iroh (ADR 0023)

The phone link uses iroh's official bindings (iroh-ffi), built by us from a pinned release with
one patch. The connector (Python) uses the wheel; the phone app (Kotlin) uses the Android library.

- **Pin:** `manifest.json` (iroh-ffi tag `v2.0.0`, commit `ea9c213`, on iroh 1.7.0, the patch's
  SHA-256). Bumping it means applying the patch again, reading iroh-ffi's migration guide, running
  `check.py` and the connector tests, and a new review (CODEOWNERS covers `build/`).
- **Patch:** `patches/0001-no-port-mapping-no-services.patch`, four changed lines:
  - `iroh` with `default-features = false` and only `metrics`, `fast-apple-datapath`,
    `tls-ring-ml-kem`: port mapping (UPnP, NAT-PMP, PCP) is left out of the connection code
    (MOB-CONN-02: AIOS never asks a router to open a port).
  - `iroh-services` removed from the dependencies and `mod services` from `src/lib.rs`: the client
    for the publisher's hosted services, which AIOS does not use, goes, and with it the
    port-mapping library.
- **Why not the published packages:** the PyPI wheel and the Maven package (`computer.iroh:iroh-android:2.0.0`)
  both still contain the port-mapping code; `check.py` fails on them (VAL-13, 2026-12-27).
- **Check:** `check.py <files>` refuses a library that holds port-mapping or hosted-service
  code. `build.py` runs it on every build.
- **Build:** `uv run python build/iroh/build.py windows-x64` (maturin, a Rust toolchain) and
  `uv run python build/iroh/build.py android-arm64` (cargo-ndk 3.5.4, NDK r28c) into
  `build/out/iroh/<target>/`, with `manifest-built.json` listing the SHA-256 of each file.
- **How it is used:** minimal preset, relays disabled, no publisher DNS
  (process-ipc v2, IPC-80). The publisher's host names stay in the library's text unused; captures
  are the proof (VAL-13).
- **Licence:** MIT or Apache-2.0.
