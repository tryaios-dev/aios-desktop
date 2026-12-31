import type { PlatformText } from "./types";

/** Ubuntu 24.04 and 26.04 (AIOS for Linux Requirements v1.0, B9). Final wording with design. */
export const LINUX: PlatformText = {
  id: "linux",
  os: "Ubuntu",
  osVersions: "Ubuntu 24.04 and 26.04",
  keyStore: "your login keyring",
  account: "Ubuntu user account",
  signIn: "Ubuntu login password",
  folders: {
    root: "~/.local/share/aios/",
    data: "~/.local/share/aios/data/",
    logs: "~/.local/share/aios/logs/",
    models: "~/.local/share/aios/models/",
    recoveryPackage: "~/.local/share/aios/recovery.pkg",
  },
  exportsFolder: "~/Documents/AIOS exports",
  diskEncryption: "full-disk encryption (LUKS)",
  diskEncryptionSettings: "the Ubuntu installer, when Ubuntu is installed",
  installer: "the .deb package",
  sep: "/",
  soundSettings: "Ubuntu Settings, under Sound",
  keys: { search: "Ctrl K", settings: "Ctrl ,", sidebar: "Ctrl \\" },
  // /opt/AIOS/resources/verifier/aios-verify (build/platforms/linux/aios-verify).
  verifyCommand: "aios-verify",
  gpuBuild: "vulkan",
  // The Linux reader sees connections and listening ports only; the firewall and shared folders
  // come back unchecked ("not_this_os"), so the firewall and sharing words are not shown yet.
  network: {
    firewall: "Ubuntu's firewall",
    firewallSwitch: "the firewall",
    securityApp: "Firewall Configuration",
    firewallPage: "Status",
    networks: { domain: "Work network", private: "Home network", public: "Public network" },
    // Ubuntu programs are not signed; where a program runs from says more about it.
    findProgram: (file) => [
      `Open System Monitor (search for it in Activities), find ${file} on the Processes tab, right-click it and choose Properties to see its command line and where it runs from.`,
      "Programs that come with Ubuntu or from App Center run from system folders such as /usr. One that runs from your home folder, Downloads or /tmp deserves a closer look.",
      "Look in App Center › Manage for something installed recently. If you did not mean to install it, remove it there.",
    ],
    fileExplorer: "Files",
    remoteDesktop: "Remote Desktop",
    remoteDesktopPage: "Settings › System › Remote Desktop",
    fileSharing: "File Sharing",
    sharingPage: "Settings › System › Sharing",
    accounts: {},
    reasons: {
      needs_administrator:
        "Ubuntu shows this only to an administrator. AIOS never asks for administrator rights, so it could not read it.",
      access_denied: "Ubuntu did not let AIOS read it.",
      not_this_os: "AIOS for Ubuntu does not read this yet.",
      timeout: "Ubuntu did not answer in time. The next check tries again.",
      failed: "Ubuntu answered with an error. The next check tries again.",
      not_on: "AIOS for Ubuntu does not read this yet.",
      overwritten: "Ubuntu overwrote the oldest entries before AIOS read them.",
    },
    // No administrator mode on Ubuntu: with no changes to approve, the screen leaves it out.
    admin: {
      logs: { sign_ins: "Failed sign-ins", activity_log: "Activity log" },
      changes: [],
      signInPage: "Settings › System › Users",
      everyProgram: "",
      folders: { desktop: "Desktop", documents: "Documents", pictures: "Pictures" },
      foldersOff: { update: "", not_read: "", company: "" },
      foldersUnread: "",
      patterns: {
        remote_access: "",
        file_sharing: "",
        tor: "",
        mining: "",
        windows_tool: "",
        odd_folder: "",
        remote_desktop: "",
      },
    },
  },
  phones: {
    firewallPrompt: "Ubuntu may ask once for your password, so phones on this network can reach AIOS. It lets in nothing else.",
    firewallDeclined: "Ubuntu did not get the permission, so phones cannot reach AIOS yet. Ask again to allow it.",
  },
  manualUpdate:
    "AIOS for Ubuntu does not update itself. To update, download the newer .deb package from the AIOS download page, check it, and install it over this one with apt. Your projects, conversations and settings are kept.",
};
