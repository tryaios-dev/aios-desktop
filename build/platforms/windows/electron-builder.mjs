// The Windows part of the packaged app's configuration (ADR 0024). Merged into
// apps/desktop/electron-builder.config.mjs; paths are relative to apps/desktop.
export default function windows() {
  return {
    extraResources: [
      // Runs the independent evidence verifier on AIOS.exe's own Node.js runtime.
      { from: "../../build/platforms/windows/installer/aios-verify.cmd", to: "verifier/aios-verify.cmd" },
      // The Desktop Connector, the one program paired phones reach (ADR 0023); started by the
      // backend when Phone access is on. Windows only in this version.
      { from: "../../build/out/connector", to: "connector" },
    ],
    win: {
      target: ["nsis"],
      // AIOS Soft Square app icon (dark A on a white rounded tile), made by build/icons/make_icons.py
      icon: "../../build/icons/icon.ico",
      // Every .exe/.dll is signed through build/platforms/windows/signing/azure-sign.js (B-04);
      // credentials come from masked CI variables only.
      signtoolOptions: {
        sign: "../../build/platforms/windows/signing/azure-sign.js",
        publisherName: "PLACEHOLDER - legal entity name",
      },
    },
    nsis: {
      oneClick: false,
      perMachine: false, // per-user install, no admin
      // The user may pick the drive or folder (default %LOCALAPPDATA%\Programs\AIOS, as before);
      // choosing D:\ installs to D:\AIOS. Downloaded models are kept in <install folder>\models.
      allowToChangeInstallationDirectory: true,
      allowElevation: false,
      deleteAppDataOnUninstall: false,
      installerIcon: "../../build/icons/icon.ico",
      uninstallerIcon: "../../build/icons/icon.ico",
      installerHeaderIcon: "../../build/icons/icon.ico",
      // "remove my data?" on uninstall, default No (AC-22)
      include: "../../build/platforms/windows/installer/installer.nsh",
    },
  };
}
