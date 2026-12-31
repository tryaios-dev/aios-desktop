import type { PlatformText } from "./types";

/** macOS on Apple silicon: being ported, not shipped yet (ADR 0024). */
export const MACOS: PlatformText = {
  id: "macos",
  os: "macOS",
  osVersions: "macOS 15 Sequoia or later on Apple silicon",
  keyStore: "the login Keychain",
  account: "macOS user account",
  signIn: "Mac login password",
  folders: {
    root: "~/Library/Application Support/AIOS/",
    data: "~/Library/Application Support/AIOS/data/",
    logs: "~/Library/Application Support/AIOS/logs/",
    models: "~/Library/Application Support/AIOS/models/",
    recoveryPackage: "~/Library/Application Support/AIOS/recovery.pkg",
  },
  exportsFolder: "~/Documents/AIOS exports",
  diskEncryption: "FileVault",
  diskEncryptionSettings: "System Settings > Privacy & Security",
  installer: "AIOS.dmg",
  sep: "/",
  soundSettings: "System Settings > Sound",
  keys: { search: "⌘K", settings: "⌘,", sidebar: "⌘\\" },
  // Not on PATH: the script inside the app (build/platforms/macos/aios-verify.sh).
  verifyCommand: "/Applications/AIOS.app/Contents/Resources/verifier/aios-verify.sh",
  gpuBuild: "metal",
  // Network security reads Windows only so far (docs/adr/0018-network-security.md): every check on a Mac
  // comes back as not_this_os. The names below are the macOS places a step would point to.
  network: {
    firewall: "macOS Firewall",
    firewallSwitch: "Firewall",
    securityApp: "System Settings",
    firewallPage: "Network › Firewall",
    networks: { domain: "Managed network", private: "Private network", public: "Public network" },
    findProgram: (file) => [
      `Open Activity Monitor (press ⌘Space and type Activity Monitor), find ${file}, double-click it and choose Open Files and Ports to see where it runs from.`,
      "Programs that come with macOS or from the App Store run from /System or /Applications and are signed by Apple or a developer you recognise. One that runs from your home folder, Downloads or /tmp deserves a closer look.",
      "Look in Finder › Applications for something installed recently. If you did not mean to install it, move it to the Bin.",
    ],
    fileExplorer: "Finder",
    remoteDesktop: "Screen Sharing",
    remoteDesktopPage: "System Settings › General › Sharing",
    fileSharing: "File Sharing",
    sharingPage: "System Settings › General › Sharing",
    accounts: {},
    reasons: {
      needs_administrator:
        "macOS shows this only to an administrator. AIOS never asks for administrator rights, so it could not read it.",
      access_denied: "macOS did not let AIOS read it.",
      not_this_os: "AIOS reads this only on Windows so far.",
      timeout: "macOS did not answer in time. The next check tries again.",
      failed: "macOS answered with an error. The next check tries again.",
      not_on: "Administrator mode is not available on macOS yet.",
      overwritten:
        "macOS deleted some of its oldest entries to make room before AIOS read them, so those were not checked. The next check reads on from here.",
    },
    // Administrator mode (failed sign-ins, the activity log, folder watch, known warning signs)
    // reads Windows' logs only so far: on a Mac it is not offered, and these names are not shown.
    admin: {
      logs: { sign_ins: "Failed sign-ins (macOS logs)", activity_log: "Activity log (macOS logs)" },
      changes: [],
      signInPage: "System Settings › Users & Groups",
      everyProgram: "",
      folders: { desktop: "Desktop", documents: "Documents", pictures: "Pictures" },
      foldersOff: {
        update: "Not yet.",
        not_read: "None, because macOS's logs are not read yet.",
        company: "None.",
      },
      foldersUnread: "not watched: macOS did not say where it is, or it is outside your home folder.",
      patterns: {
        remote_access: "reached a remote-access service, such as AnyDesk or TeamViewer, and is not a browser.",
        file_sharing: "reached a file-sharing site often used to take files away, such as MEGA.",
        tor: "looked up a Tor (.onion) address.",
        mining: "connected to a crypto-mining pool.",
        windows_tool: "connected out. It is a macOS tool that normally never goes online.",
        odd_folder: "connected out from a folder programs are not installed in, such as a temporary folder.",
        remote_desktop: "opened a remote desktop connection, and is not macOS's own Screen Sharing.",
      },
    },
  },
  // No signed update feed until macOS builds are signed and notarised (ADR 0024, D2).
  phones: {
    firewallPrompt: "macOS may ask once whether AIOS can accept incoming connections, so phones on this network can reach AIOS. It lets in nothing else.",
    firewallDeclined: "macOS did not get the permission, so phones cannot reach AIOS yet. Ask again to allow it.",
  },
  manualUpdate:
    "This test build of AIOS for macOS does not update itself. To update, download the newer AIOS.dmg, open it and drag AIOS to Applications, replacing this one. Your projects, conversations and settings are kept.",
};
