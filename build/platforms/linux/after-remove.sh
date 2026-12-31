#!/bin/bash
# AIOS .deb, after removal (P7). Removing the package never touches anyone's data folder
# (~/.local/share/aios) or the keys in their login keyring; the tester guide says how to delete
# them by hand. On an update (dpkg calls this with "upgrade") nothing is removed.
# The single quotes are meant: the names in them are filled in when the package is built.
# shellcheck disable=SC2016
set -e

case "$1" in
  remove | purge)
    if [ "$(readlink '/usr/bin/${executable}' 2>/dev/null)" = '/opt/${sanitizedProductName}/${executable}' ]; then
      rm -f '/usr/bin/${executable}'
    fi
    if [ -f '/etc/apparmor.d/${executable}' ]; then
      if command -v apparmor_parser >/dev/null 2>&1 && [ -d /sys/kernel/security/apparmor ]; then
        apparmor_parser --remove '/etc/apparmor.d/${executable}' >/dev/null 2>&1 || true
      fi
      rm -f '/etc/apparmor.d/${executable}'
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
      update-desktop-database /usr/share/applications || true
    fi
    ;;
esac
exit 0
