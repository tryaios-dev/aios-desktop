#!/bin/bash
# AIOS .deb, after install and after an update (AIOS for Linux Requirements v1.0, P1, P3).
# electron-builder fills in ${executable} (aios) and ${sanitizedProductName} (AIOS).
# Runs as root inside apt. It never reads or writes anyone's data folder (~/.local/share/aios).
# The single quotes are meant: the names in them are filled in when the package is built.
# shellcheck disable=SC2016,SC2154
set -e

APP='/opt/${sanitizedProductName}'

# The launcher entry starts /opt/AIOS/aios; this makes `aios` work from a terminal too.
ln -sf "$APP/${executable}" '/usr/bin/${executable}'

# The Chromium sandbox stays on (R9, P3). Ubuntu 24.04 and later restrict unprivileged user
# namespaces with AppArmor, so Chromium's namespace sandbox needs a profile that allows them
# for this one program: the same kind Ubuntu ships for Chrome and other Chromium apps. It is
# installed only when this AppArmor understands it (abi 4.0, Ubuntu 24.04 and later).
PROFILE_SOURCE="$APP/resources/apparmor/${executable}"
PROFILE_TARGET='/etc/apparmor.d/${executable}'
if [ -d /etc/apparmor.d ] && command -v apparmor_parser >/dev/null 2>&1 \
  && apparmor_parser --skip-kernel-load --debug "$PROFILE_SOURCE" >/dev/null 2>&1; then
  cp -f "$PROFILE_SOURCE" "$PROFILE_TARGET"
  chmod 0644 "$PROFILE_TARGET"
  if ! { [ -x /usr/bin/ischroot ] && /usr/bin/ischroot; } && [ -d /sys/kernel/security/apparmor ]; then
    apparmor_parser --replace --write-cache --skip-read-cache "$PROFILE_TARGET" || true
  fi
fi

# Where user namespaces are not available at all, Chromium falls back to its setuid sandbox
# helper, which must be owned by root with mode 4755. It is never used while the namespace
# sandbox works.
chown root:root "$APP/chrome-sandbox"
chmod 4755 "$APP/chrome-sandbox"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
