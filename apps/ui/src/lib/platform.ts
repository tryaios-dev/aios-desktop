/**
 * Every operating-system word the screens show, in one place. AIOS ships for Windows only; another
 * OS gets its own entry here (same ids as the desktop and Python platform layers) and the screens
 * stay unchanged. A UI test fails if Windows wording appears anywhere else.
 */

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
}

export interface NetworkText {
  /** What AIOS calls the firewall on its own screens. */
  firewall: string;
  /** The switch as the OS's security app labels it. */
  firewallSwitch: string;
  securityApp: string;
  firewallPage: string;
  networks: { domain: string; private: string; public: string };
  taskManager: string;
  taskManagerKeys: string;
  fileExplorer: string;
  installedApps: string;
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
    taskManager: "Task Manager",
    taskManagerKeys: "Ctrl+Shift+Esc",
    fileExplorer: "File Explorer",
    installedApps: "Settings › Apps › Installed apps",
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
};

/** Platforms AIOS ships for, by id. Add an entry when another OS is ported. */
export const PLATFORM_TEXT: Record<string, PlatformText> = { windows: WINDOWS };

/** The wording for this installation. Windows is the only shipped platform. */
export const platform: PlatformText = WINDOWS;
