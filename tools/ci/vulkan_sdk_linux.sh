#!/bin/bash
# Install the Vulkan SDK pinned in build/engines/<engine>/manifest.json (the same one the Windows
# build uses, R11) for a Linux engine build, and export VULKAN_SDK and PATH to the following CI
# steps (.github/actions/setup-native).
#   tools/ci/vulkan_sdk_linux.sh build/engines/llama/manifest.json
set -euo pipefail
version=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["vulkan_sdk"])' "$1")
dest="${RUNNER_TEMP:-/tmp}/vulkansdk"
mkdir -p "$dest"
curl -sfL -o "$dest/sdk.tar.xz" \
  "https://sdk.lunarg.com/sdk/download/$version/linux/vulkansdk-linux-x86_64-$version.tar.xz"
tar -xJf "$dest/sdk.tar.xz" -C "$dest"
sdk="$dest/$version/x86_64"
test -x "$sdk/bin/glslc"
echo "VULKAN_SDK=$sdk" >> "$GITHUB_ENV"
echo "$sdk/bin" >> "$GITHUB_PATH"
echo "Vulkan SDK $version in $sdk"
