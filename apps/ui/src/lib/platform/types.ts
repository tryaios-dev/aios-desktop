import type { EngineBuild } from "../types";

/** Every operating-system word and fact the screens show, for one OS. */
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
  /** Keyboard shortcuts as the screens show them. */
  keys: { search: string; settings: string; sidebar: string };
  /** How an auditor runs the bundled evidence verifier on an export (the file name follows). */
  verifyCommand: string;
  /** The engine build that runs on the graphics card here, as in build/targets.json. */
  gpuBuild: EngineBuild;
  /** Network security: the OS's own names for what it reads and where its steps send a person. */
  network: NetworkText;
  /** Phones and tablets (ADR 0023): the one approval that lets phones on this network reach AIOS. */
  phones: { firewallPrompt: string; firewallDeclined: string };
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
