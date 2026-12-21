/**
 * Every operating-system word the screens show, in one place. Each OS has its own entry here (same
 * ids as the desktop and Python platform layers) and the screens stay unchanged. The entry is
 * chosen at start from the platform id the bridge passes. A UI test fails if OS wording appears
 * anywhere else.
 */
import { platformId } from "@/bridge";

export interface PlatformText {
  /** Same id as `apps/desktop/src/main/platform` and `aios_common.platforms`. */
  id: string;
  /** "Windows" */
  os: string;
  /** Shown next to the version in Settings > About. */
  osVersions: string;
  /** Where keys are kept. */
  keyStore: string;
  /** The user's account on this computer. */
  account: string;
  /** What protects the key store. */
  signIn: string;
  /** Data folders as the user would type them. */
  folders: { root: string; data: string; logs: string; models: string; recoveryPackage: string };
  /** Where the browser preview pretends an export was saved (the desktop app asks the user). */
  exportsFolder: string;
  /** Full-disk encryption, and where to turn it on. */
  diskEncryption: string;
  diskEncryptionSettings: string;
  /** The installer file (the offline model package sits next to it). */
  installer: string;
  /** Path separator for showing file paths. */
  sep: string;
  /** Where the microphone is switched on. */
  soundSettings: string;
  /** Network security: the OS's own names for what it reads and where its steps send a person. */
  network: NetworkText;
  /** Null: AIOS checks for updates itself. Otherwise how a newer version is installed by hand,
   * shown in Settings > General instead of the update check. */
  manualUpdate: string | null;
}

export interface NetworkText {
  /** What AIOS calls the firewall on its own screens. */
  firewall: string;
  /** The switch as the OS's security app labels it. */
  firewallSwitch: string;
  securityApp: string;
  firewallPage: string;
  networks: { domain: string; private: string; public: string };
  /** How to find a running program's file and who made it, and how to remove what installed it:
   * the steps of a program finding, before the advice to ask first. */
  findProgram: (file: string) => string[];
  fileExplorer: string;
  remoteDesktop: string;
  remoteDesktopPage: string;
  fileSharing: string;
  sharingPage: string;
  /** Who can open a folder, named by the account's SID (the same in every language). */
  accounts: Record<string, string>;
  /** Why something could not be read, by the backend's reason code. */
  reasons: { needs_administrator: string; access_denied: string; not_this_os: string; timeout: string; failed: string; not_on: string; overwritten: string };
  /** Version 2, administrator mode: the logs the OS writes, and the changes the one approval makes. */
  admin: {
    /** Each log, as the OS names it. */
    logs: { sign_ins: string; activity_log: string };
    /** The listed changes, in the order they are made. */
    changes: string[];
    /** Where a person sees and controls how they sign in. */
    signInPage: string;
    /** Who else can read the logs while it is on: the OS gives access to an account, not a program. */
    everyProgram: string;
    /** The folders watched for bursts of file changes (F9), as the OS names them. */
    folders: { desktop: string; documents: string; pictures: string };
    /** Why no folder is watched, by the backend's code. */
    foldersOff: { update: string; not_read: string; company: string };
    /** After the names of folders whose place the OS did not give. */
    foldersUnread: string;
    /** The known warning signs (F10), by the backend's group code: what the program did, after its name. */
    patterns: Record<"remote_access" | "file_sharing" | "tor" | "mining" | "windows_tool" | "odd_folder" | "remote_desktop", string>;
  };
}

const WINDOWS: PlatformText = {
  id: "windows",
  os: "Windows",
  osVersions: "Windows 10 and 11",
  keyStore: "Windows Credential Manager",
  account: "Windows account",
  signIn: "Windows sign-in",
  folders: {
    root: "%LOCALAPPDATA%\\AIOS\\",
    data: "%LOCALAPPDATA%\\AIOS\\data\\",
    logs: "%LOCALAPPDATA%\\AIOS\\logs\\",
    models: "%LOCALAPPDATA%\\AIOS\\models\\",
    recoveryPackage: "%LOCALAPPDATA%\\AIOS\\recovery.pkg",
  },
  exportsFolder: "%USERPROFILE%\\Documents\\AIOS exports",
  diskEncryption: "BitLocker",
  diskEncryptionSettings: "Windows settings",
  installer: "Setup.exe",
  sep: "\\",
  soundSettings: "Windows sound settings",
  network: {
    firewall: "Windows Firewall",
    firewallSwitch: "Microsoft Defender Firewall",
    securityApp: "Windows Security",
    firewallPage: "Firewall & network protection",
    networks: { domain: "Domain network", private: "Private network", public: "Public network" },
    findProgram: (file) => [
      `Open Task Manager (Ctrl+Shift+Esc), find ${file} under Details, right-click it and choose Open file location.`,
      "Right-click the file, choose Properties, and look on the Digital Signatures and Details tabs for a publisher you recognise.",
      "Look in Settings › Apps › Installed apps for something installed recently. If you did not mean to install it, remove it there.",
    ],
    fileExplorer: "File Explorer",
    remoteDesktop: "Remote Desktop",
    remoteDesktopPage: "Settings › System › Remote Desktop",
    fileSharing: "File and printer sharing",
    sharingPage: "Settings › Network & internet › Advanced network settings › Advanced sharing settings",
    accounts: {
      "S-1-1-0": "Everyone",
      "S-1-5-7": "Anyone, without signing in",
      "S-1-5-11": "Everyone who signs in",
      "S-1-5-32-545": "Users of this computer",
      "S-1-5-32-544": "Administrators of this computer",
      "S-1-5-32-546": "Guests",
      "S-1-5-18": "Windows itself",
      "S-1-3-0": "The owner of each file",
    },
    reasons: {
      needs_administrator:
        "Windows shows this only to an administrator, so AIOS could not read it. Administrator mode does not change that: it reads only the logs it lists.",
      access_denied: "Windows did not let AIOS read it.",
      not_this_os: "Only Windows has this, and this computer is not running Windows.",
      timeout: "Windows did not answer in time. The next check tries again.",
      failed: "Windows answered with an error. The next check tries again.",
      not_on: "Administrator mode is off, or Windows does not write this log here.",
      overwritten:
        "Windows deleted some of its oldest entries to make room before AIOS read them, so those were not checked. The next check reads on from here.",
    },
    admin: {
      logs: {
        sign_ins: "Failed sign-ins (Windows' Security log)",
        activity_log: "Activity log (Sysmon, built into Windows 11)",
      },
      changes: [
        "Windows notes failed sign-ins, if that is off. It is on by default.",
        "Your Windows account may read the Security log and the activity log. While administrator mode is on, so can every program you run, not only AIOS.",
        "Windows 11's built-in Sysmon is switched on, with settings that note connections, site names, and which program made or deleted files in your Desktop, Documents and Pictures folders. Sysmon's log names those files; AIOS keeps only how many. If your organisation already runs Sysmon, AIOS only reads it.",
      ],
      signInPage: "Settings › Accounts › Sign-in options",
      everyProgram:
        "While this is on, every program you run can read the Security log and the activity log, not only AIOS: Windows gives that access to your account, not to one program. The activity log holds the names of files made or deleted in your Desktop, Documents and Pictures folders. Switching off takes it back.",
      folders: { desktop: "Desktop", documents: "Documents", pictures: "Pictures" },
      foldersOff: {
        update: "Not yet. Switch administrator mode off and on again to watch them.",
        not_read: "None, because the activity log is not being read.",
        company: "None. Your organisation's Sysmon is read as it is, and AIOS adds no folders to it.",
      },
      foldersUnread: "not watched: Windows did not say where it is, or it is outside your user folder.",
      patterns: {
        remote_access: "reached a remote-access service, such as AnyDesk or TeamViewer, and is not a browser.",
        file_sharing: "reached a file-sharing site often used to take files away, such as MEGA.",
        tor: "looked up a Tor (.onion) address.",
        mining: "connected to a crypto-mining pool.",
        windows_tool: "connected out. It is a Windows tool that normally never goes online.",
        odd_folder: "connected out from a folder programs are not installed in, such as Public or Temp.",
        remote_desktop: "opened a Remote Desktop connection, and is not Windows' own Remote Desktop.",
      },
    },
  },
  manualUpdate: null,
};

/** Ubuntu 24.04 and 26.04 (AIOS for Linux Requirements v1.0, B9). Final wording with design. */
const LINUX: PlatformText = {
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
  manualUpdate:
    "AIOS for Ubuntu does not update itself. To update, download the newer .deb package from the AIOS download page, check it, and install it over this one with apt. Your projects, conversations and settings are kept.",
};

/** The Flatpak, on any Linux desktop (ADR 0022): no words that only fit Ubuntu. Final wording with design. */
const FLATPAK: PlatformText = {
  ...LINUX,
  id: "linux-flatpak",
  os: "Linux",
  osVersions: "Linux, installed with Flatpak",
  account: "Linux user account",
  signIn: "Linux login password",
  folders: {
    root: "~/.var/app/com.tryaios.aios/data/aios/",
    data: "~/.var/app/com.tryaios.aios/data/aios/data/",
    logs: "~/.var/app/com.tryaios.aios/data/aios/logs/",
    models: "~/.var/app/com.tryaios.aios/data/aios/models/",
    recoveryPackage: "~/.var/app/com.tryaios.aios/data/aios/recovery.pkg",
  },
  diskEncryptionSettings: "your system's installer, when Linux is installed",
  installer: "the Flatpak package",
  soundSettings: "your system's sound settings",
  network: {
    ...LINUX.network,
    firewall: "your firewall",
    securityApp: "your firewall's settings",
    findProgram: (file) => [
      `Open your system monitor, find ${file} in the list of processes, and look at where it runs from.`,
      "Programs from your system's own app store run from system folders such as /usr. One that runs from your home folder, Downloads or /tmp deserves a closer look.",
      "Look in your app store for something installed recently. If you did not mean to install it, remove it there.",
    ],
    reasons: {
      needs_administrator:
        "Linux shows this only to an administrator. AIOS never asks for administrator rights, so it could not read it.",
      // The connections and listening ports (aios_common.platforms.flatpak).
      access_denied:
        "Flatpak keeps AIOS apart from your other programs, so AIOS cannot see what they connect to. This does not mean there is nothing to find.",
      not_this_os: "The Flatpak version of AIOS does not read this.",
      timeout: "Linux did not answer in time. The next check tries again.",
      failed: "Linux answered with an error. The next check tries again.",
      not_on: "The Flatpak version of AIOS does not read this.",
      overwritten: "Linux overwrote the oldest entries before AIOS read them.",
    },
  },
  manualUpdate:
    "The Flatpak version of AIOS does not update itself. To update, download the newer Flatpak package from the AIOS download page, check it, and install it over this one with flatpak install. Your projects, conversations and settings are kept.",
};

/** Platforms AIOS has wording for, by id. Add an entry when another OS is ported. */
export const PLATFORM_TEXT: Record<string, PlatformText> = { windows: WINDOWS, linux: LINUX, "linux-flatpak": FLATPAK };

/** The wording for `id`; Windows when the id is unknown or absent (the browser preview). */
export function platformText(id: string | undefined): PlatformText {
  return (id !== undefined && PLATFORM_TEXT[id]) || WINDOWS;
}

/** The wording for this installation, from the platform id the bridge passes (B9). */
export const platform: PlatformText = platformText(platformId());
