#!/bin/bash
# The Flatpak installs from its one file and works in its sandbox (ADR 0022): every bundled program
# finds its libraries in the runtime, HTTPS uses the runtime's OpenSSL, an engine starts the way the
# backend starts it, and removing the app leaves the data folder. Run from the repository root,
# with Flathub set up for the user. The test machines prove the rest.
#   tools/ci/flatpak_install_check.sh path/to/aios_<version>_x86_64.flatpak
set -euo pipefail
bundle=$(readlink -f "$1")
id=com.tryaios.aios
fail() { echo "FAIL $*"; exit 1; }
pass() { echo "PASS $*"; }
in_sandbox() { flatpak run --user --command="$1" "$id" "${@:2}"; }

flatpak install --user --noninteractive "$bundle" >/dev/null || fail "flatpak could not install the bundle"
pass "one command installs $(flatpak info --user "$id" | sed -n 's/^ *Ref: *//p')"

# Read inside the sandbox, against the runtime the app really gets.
in_sandbox bash -s <<'SANDBOX' || fail "the bundle does not fit the runtime"
set -euo pipefail
app=/app/lib/com.tryaios.aios
fail() { echo "FAIL $*"; exit 1; }
missing=""
while IFS= read -r -d '' f; do
  if [ "$(head -c4 "$f" | tr -d '\0')" = $'\x7fELF' ]; then
    # The engines' own libraries sit next to them; the backend gives them LD_LIBRARY_PATH too.
    # PyInstaller's starter does the same with _internal (libbz2.so.1.0 is there, not in the runtime).
    out=$(LD_LIBRARY_PATH="$(dirname "$f"):${f%%/_internal/*}/_internal" ldd "$f" 2>&1 || true)
    if grep -q "not found" <<<"$out"; then missing+="$f: $(grep 'not found' <<<"$out" | tr -s ' \t' ' ')"$'\n'; fi
  fi
done < <(find "$app" -type f \( -perm -u+x -o -name '*.so' -o -name '*.so.*' \) -print0)
test -z "$missing" || { printf '%s' "$missing"; fail "libraries missing in the runtime"; }
echo "PASS every bundled program and library finds what it needs"

bundled=$(find "$app/resources" \( -name 'libssl.so*' -o -name 'libcrypto.so*' \) -print)
test -z "$bundled" || { echo "$bundled"; fail "the package carries its own OpenSSL"; }
for program in backend evidence-writer; do
  for module in _ssl _hashlib; do
    f=$(find "$app/resources/$program/_internal" -name "$module.cpython-*.so" -print -quit)
    test -n "$f" || fail "$program has no $module module"
    grep -qE 'libcrypto\.so\.3 => /(usr/)?lib/' <<<"$(ldd "$f")" || fail "$program $module does not load the runtime's OpenSSL"
  done
  code=0
  # The backend's environment as platform/flatpak.ts makes it.
  echo '{}' | env -i HOME="$HOME" OPENSSL_CONF=/dev/null "$app/resources/$program/$program" >/dev/null 2>&1 || code=$?
  test "$code" = 2 || fail "$program exited with $code, expected 2 (bad handshake)"
done
echo "PASS backend and evidence writer use the runtime's OpenSSL, start, and refuse a bad handshake"

test ! -e "$HOME/.bashrc" || fail "the sandbox can see the home folder"
test -r /run/host/os-release || fail "the computer's own os-release is not visible"
test -d /run/host/etc || fail "the operator folder's place (/run/host/etc) is not visible"
echo "PASS the home folder is out of reach, the computer's /etc is readable"
SANDBOX

# The launcher exactly as the backend uses it (setpriv is not in the runtime, IPC-50).
mapfile -d '' -t launcher < <(uv run python -c '
import sys
from aios_common.platforms import FlatpakPlatform
sys.stdout.write("".join(a + "\0" for a in FlatpakPlatform.child_launcher))')
for engine in llama/cpu/llama-server llama/vulkan/llama-server whisper/cpu/whisper-server whisper/vulkan/whisper-server; do
  in_sandbox "${launcher[0]}" "${launcher[@]:1}" "/app/lib/$id/resources/$engine" --help >/dev/null 2>&1 \
    || fail "$engine does not start through the launcher"
done
pass "all four engines start through the parent-death launcher"

out=$(in_sandbox "/app/lib/$id/resources/verifier/aios-verify" --help 2>&1 || true)
grep -q "usage: aios-verify" <<<"$out" || { echo "$out"; fail "aios-verify does not run (P9)"; }
pass "aios-verify runs"

data="$HOME/.var/app/$id/data/aios/data"
mkdir -p "$data" && echo keep > "$data/ci-marker"
flatpak uninstall --user --noninteractive "$id" >/dev/null
test "$(cat "$data/ci-marker")" = keep || fail "removal touched the data folder (P7)"
rm "$data/ci-marker"
pass "removal takes the program and leaves the data folder (P7)"
