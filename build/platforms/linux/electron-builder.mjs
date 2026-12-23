// The Linux part of the packaged app's configuration (ADR 0023; AIOS for Linux Requirements v1.0,
// P1 to P3, P7, P9). Merged into apps/desktop/electron-builder.config.mjs; paths are relative to
// apps/desktop.
//
// Ubuntu Desktop 24.04 and 26.04 LTS, x86_64. Built only on the pinned ubuntu-24.04 runner
// (build/targets.json, P4), so the same files start on 26.04.
export default function linux({ target }) {
  return {
    extraResources: [
      // Runs the independent evidence verifier on the app's own Node.js runtime (P9).
      { from: "../../build/platforms/linux/aios-verify", to: "verifier/aios-verify" },
      // Allows user namespaces for /opt/AIOS/aios only, so the Chromium sandbox starts (P3).
      { from: "../../build/platforms/linux/apparmor-profile", to: "apparmor/aios" },
    ],
    linux: {
      target: target.package.map((format) => ({ target: format, arch: [target.arch] })),
      executableName: "aios", // /opt/AIOS/aios, and `aios` on PATH
      icon: "../../build/icons/icon.png", // AIOS Soft Square app icon (build/icons/make_icons.py)
      category: "Office",
      synopsis: "Private AI workspace that runs on this computer",
      description:
        "AIOS keeps your AI conversations, projects and documents encrypted on this computer and answers with a local AI model. Keys are kept in your login keyring.",
      maintainer: "PLACEHOLDER - legal entity name <placeholder@example.invalid>",
      vendor: "PLACEHOLDER - legal entity name",
    },
    deb: {
      packageName: "aios",
      artifactName: "aios_${version}_amd64.${ext}",
      packageCategory: "utils",
      priority: "optional",
      afterInstall: "../../build/platforms/linux/after-install.sh",
      afterRemove: "../../build/platforms/linux/after-remove.sh", // never touches the data folder (P7)
      // P2: one apt command installs everything on a clean system. Each t64 name is the 24.04 and
      // later package; the plain name keeps older dependency resolvers satisfied.
      depends: [
        "libc6 (>= 2.39)", // built on 24.04 (P4)
        "libgtk-3-0t64 | libgtk-3-0",
        "libnotify4",
        "libnss3",
        "libxss1",
        "libxtst6",
        "libxkbcommon0",
        "libgbm1",
        "libdrm2",
        "libasound2t64 | libasound2",
        "libatspi2.0-0t64 | libatspi2.0-0",
        "libuuid1",
        "libsecret-1-0",
        "libssl3t64 | libssl3", // HTTPS and hashing: the system's OpenSSL, patched by apt (ADR 0019)
        "xdg-utils",
        "libvulkan1", // the Vulkan loader for the GPU engines (B12)
        "util-linux", // setpriv: children die with the backend (B6)
      ],
      // The login keyring (Secret Service). Not a hard dependency: without it AIOS says why and
      // stops (R3), which the test machine without a keyring service proves.
      recommends: ["gnome-keyring"],
    },
  };
}
