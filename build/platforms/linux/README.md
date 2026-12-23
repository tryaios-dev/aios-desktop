How AIOS is built and packaged for Ubuntu Desktop 24.04 and 26.04 LTS, x86_64 (one `.deb`; AIOS
for Linux Requirements v1.0, ADR 0019). Merged into the shared build by ADR 0023's layout.

| File | What it does |
| --- | --- |
| `settings.py` | The engines' CMake flags and shipped files on Linux (run-time CPU selection, unversioned libraries found next to the program, the pinned Vulkan SDK's loader) |
| `electron-builder.mjs` | The Linux part of the packaging configuration: the `.deb`, its dependencies and scripts (P1 to P3, P7, P9) |
| `aios-verify` | Runs the independent evidence verifier on the app's own Node.js runtime (P9): `/opt/AIOS/resources/verifier/aios-verify export.zip` |
| `after-install.sh` | `.deb` postinst: `aios` on PATH, the AppArmor profile that lets the Chromium sandbox start on Ubuntu 24.04 and later, the root 4755 sandbox helper as a fallback (P3, ADR 0019) |
| `after-remove.sh` | `.deb` postrm: removes the link and the profile on `remove`/`purge`, never the data folder or keys (P7); nothing on an update |
| `apparmor-profile` | `/etc/apparmor.d/aios`: unconfined, `userns` only, for `/opt/AIOS/aios` |

On Ubuntu an offline package needs no installer step (P8): model files placed in
`~/.local/share/aios/models/offline/` are checked and installed at first run by the same step as
on Windows (`build/platforms/windows/installer/README.md`).
