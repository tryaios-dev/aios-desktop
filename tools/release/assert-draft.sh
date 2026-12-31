#!/bin/bash
# Fails unless the GitHub release for this tag is still a draft (release.yml). Files are added to a
# draft only: re-running a release can never replace a file on one that is already published.
#   tools/release/assert-draft.sh v0.1.0          (needs GH_TOKEN, and GH_REPO outside a checkout)
set -euo pipefail
draft=$(gh release view "$1" --json isDraft --jq .isDraft)
if [ "$draft" != "true" ]; then
  echo "::error::release $1 is already published: its files are never replaced. Make a new tag."
  exit 1
fi
