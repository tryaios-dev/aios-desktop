# AIOS on Linux (pilot guide, Linux page, P12, draft)

For testers and first users of the Linux build. Sections 1 to 8 are the `.deb` for Ubuntu; on any other
distribution use the Flatpak, section 9. AIOS on Linux is the same app as on Windows, with
the same privacy rules: your projects, conversations and documents are stored encrypted on this
computer, and answers come from an AI model that runs here too.

> Draft, 8 Dec 2026. The Linux build is released only when every T line of the Linux
> requirements passes on the test machines and the security review has approved the Linux rules.
> Until then the installed app shows "This version of AIOS does not run on this operating system".

## 1. Before you start

- **Ubuntu Desktop 24.04 LTS or 26.04 LTS**, 64-bit (x86_64), the standard desktop session.
- At least 8 GB of memory; 16 GB is recommended for the suggested model.
- About 10 GB of free disk space in your home folder for one AI model.
- Graphics: NVIDIA, AMD and Intel cards are used through Vulkan, with no extra install beyond
  the driver Ubuntu offers. Without a usable card, AIOS answers with the processor.
- Your **login keyring** must be available. It is part of Ubuntu Desktop; see section 5.

## 2. Check the download, then install

You receive three files: the package (`aios_<version>_amd64.deb`), its checksum
(`….deb.sha256`) and its signature (`….deb.asc`). The AIOS signing key is published on the AIOS
website; import it once with `gpg --import`.

In a terminal, in the folder with the three files:

```sh
sha256sum -c aios_<version>_amd64.deb.sha256
gpg --verify aios_<version>_amd64.deb.asc aios_<version>_amd64.deb
sudo apt install ./aios_<version>_amd64.deb
```

The first line must say `OK`, the second `Good signature`. If either does not, do not install the
package and tell the AIOS team. Installing needs an administrator password; running AIOS does not.
`apt` installs everything AIOS needs, including the Vulkan loader.

Start AIOS from the app launcher (search for **AIOS**), or type `aios` in a terminal.

AIOS always runs with the Chromium sandbox on. Nothing in this guide or in AIOS asks you to turn
off a protection of your system.

## 3. Where your data is

| What | Where |
| --- | --- |
| Encrypted conversations, projects and documents | `~/.local/share/aios/data/` |
| AI models you install | `~/.local/share/aios/models/` |
| Backups made with **Back up now** | the folder you choose |
| Logs (no content, ever) | `~/.local/share/aios/logs/` |
| The program | `/opt/AIOS/` |
| Settings an administrator sets for everyone (Company AI server) | `/etc/aios/operator.json` |

If `XDG_DATA_HOME` is set, `~/.local/share` above is that folder instead. The data folder is
readable only by your user account.

**Offline install of a model:** put the model file (`.gguf`, from the AIOS team) in
`~/.local/share/aios/models/offline/` before the first start. AIOS checks it and installs it during
setup, without downloading.

## 4. Disk encryption

A stolen computer is safe only if the whole disk is encrypted. On Ubuntu this is **full-disk
encryption (LUKS)**, chosen when Ubuntu is installed ("Encrypt the new Ubuntu installation").
It cannot be turned on later without reinstalling Ubuntu.

## 5. The login keyring

AIOS keeps its keys (the database key, the signing key and any API keys) in your **login
keyring**, never in a file. Ubuntu unlocks the keyring when you sign in with your password.

- **Automatic login:** the keyring stays locked. When AIOS starts, Ubuntu asks for your password
  to unlock it. If you cancel, AIOS shows "AIOS could not start: the keyring is locked or not
  available" and stops without writing anything. Unlock it and choose **Retry**.
- **No keyring at all** (some minimal installs): AIOS shows the same message. Install the Ubuntu
  keyring with `sudo apt install gnome-keyring`, sign out and in again.

## 6. Updates

AIOS for Ubuntu does not update itself and does not check for newer versions. To update,
download the newer package with its checksum and signature, then run the same three lines as in
section 2 with the newer file. Your projects, conversations, settings and the activity record are
kept. As on Windows, AIOS backs up the database before it changes its format.

## 7. Remove AIOS

```sh
sudo apt remove aios
```

This removes the program. It **does not** remove your data or your keys, so a reinstall finds
everything again. To delete your data as well (this cannot be undone; make a backup first if you
may want it):

1. Delete the folder `~/.local/share/aios`.
2. Open **Passwords and Keys** (Seahorse), choose **Login**, and delete the entries named
   **AIOS**.

## 8. Help

Use **Settings > Health > Save a support bundle** as on Windows, and send it to the AIOS team. It
holds logs without content.

## 9. The Flatpak (Fedora, Debian, Arch, openSUSE and other desktops)

On Ubuntu 24.04 and 26.04 use the `.deb`. Everywhere else, the Flatpak is the same app in a sandbox. It
needs a 64-bit (x86_64) desktop with Flatpak and a login keyring: GNOME and KDE Plasma have one.
Memory, disk space and graphics are as in section 1.

**Install.** You receive `aios_<version>_x86_64.flatpak` with its `.sha256` and `.asc`. Check both as in
section 2, then:

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user ./aios_<version>_x86_64.flatpak
```

The first line lets Flatpak download the runtime AIOS needs. No administrator password is needed.
Start AIOS from the app launcher, or with `flatpak run com.tryaios.aios`.

**What is different from the `.deb`:**

- **Your data** is in `~/.var/app/com.tryaios.aios/data/aios/`, with the same folders inside. An offline
  model goes in `models/offline/` there.
- **It does not see the data of a `.deb` on the same computer**, and the other way round. To move, make a
  backup in one and restore it in the other with your recovery key.
- **Your files stay out of reach** until you pick them in a dialog. A picked file or folder shows as
  `/run/user/…/doc/…`: that is the system's name for the one thing you shared.
- **Network security** cannot see your other programs and says "Could not check".
- **Checking an activity record export** with the independent verifier:

  ```sh
  flatpak run --command=/app/lib/com.tryaios.aios/resources/verifier/aios-verify --file-forwarding com.tryaios.aios @@ export.zip @@
  ```

**Update.** Install the newer file the same way, over the old one. Your data is kept.

**Remove.** `flatpak uninstall --user com.tryaios.aios` removes the program and keeps your data and keys.
With `--delete-data` it also deletes your data, which cannot be undone. The keys are the entries
named **AIOS (Flatpak)** in your keyring.
