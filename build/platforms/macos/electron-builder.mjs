// The macOS part of the packaged app's configuration (ADR 0023). Merged into
// apps/desktop/electron-builder.config.mjs; paths are relative to apps/desktop.
//
// No Developer ID while AIOS is developed (ADR 0023, D2): an ad-hoc signature only (adhoc-sign.mjs).
// Such a build is for internal testing (see docs/development/macos.md), and it has no auto-update.
import adhocSign from "./adhoc-sign.mjs";

export default function macos({ target }) {
  return {
    afterPack: adhocSign,
    extraResources: [
      // Runs the independent evidence verifier on the app's own Node.js runtime.
      { from: "../../build/platforms/macos/aios-verify.sh", to: "verifier/aios-verify.sh" },
    ],
    mac: {
      target: target.package.map((format) => ({ target: format, arch: [target.arch] })),
      icon: "../../build/icons/icon.icns",
      category: "public.app-category.productivity",
      // Oldest macOS AIOS runs on (ADR 0023, D7), the same as the engines' deployment target
      // (DEPLOYMENT_TARGET in settings.py). macOS refuses to open the app on anything older.
      minimumSystemVersion: "15.0",
      // No signing identity (D2: none while AIOS is developed); afterPack signs ad hoc instead.
      // The hardened runtime and its entitlements are prepared for when signing comes.
      identity: null,
      hardenedRuntime: false,
      entitlements: "../../build/platforms/macos/entitlements.mac.plist",
      entitlementsInherit: "../../build/platforms/macos/entitlements.mac.plist",
      extendInfo: {
        // Shown by macOS when dictation first asks for the microphone (ADR 0016).
        NSMicrophoneUsageDescription:
          "AIOS listens only while you dictate. The sound is turned into text on this Mac and is not kept.",
      },
    },
    dmg: {
      title: "AIOS",
    },
  };
}
