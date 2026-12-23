#!/bin/sh
# Independent evidence verifier (apps/verifier-cli). Runs on the Node.js runtime inside AIOS.app,
# so an auditor needs nothing else installed:  aios-verify.sh export.zip [more.zip] [--json]
# Lives in AIOS.app/Contents/Resources/verifier/.
here=$(cd "$(dirname "$0")" && pwd)
ELECTRON_RUN_AS_NODE=1 exec "$here/../../MacOS/AIOS" "$here/dist/cli.js" "$@"
