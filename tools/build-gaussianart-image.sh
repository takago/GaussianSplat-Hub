#!/usr/bin/env bash
# Build the independent, pinned upstream CPU image. No implicit clone or push.
set -Eeuo pipefail
[[ $# == 1 ]] || { echo 'Usage: bash tools/build-gaussianart-image.sh /path/to/GaussianArt' >&2; exit 2; }
root=$1
tag=v0.1.5
commit=47cf4455b21c6e8d6fdb554bd2bfcc08ec1adb56
image=gaussianart:v0.1.5-47cf4455b21c
[[ $(git -C "$root" rev-parse "$tag^{commit}") == "$commit" ]] || { echo 'Unexpected GaussianArt release tag' >&2; exit 1; }
# Build from tracked tag contents, not the working tree. No private .env or
# untracked credentials are sent to Docker. Use upstream's own Dockerfile.
git -C "$root" archive --format=tar "$commit" | docker build --tag "$image" -
printf 'Built %s\n' "$image"
