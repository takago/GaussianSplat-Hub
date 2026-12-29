#!/usr/bin/env bash
# Build the independent, pinned upstream CPU image. No implicit clone or push.
set -Eeuo pipefail
[[ $# == 1 ]] || { echo 'Usage: bash tools/build-gaussianart-image.sh /path/to/GaussianArt' >&2; exit 2; }
root=$1
tag=v0.1.6
commit=b0d91ca58b5120e75c8ea35470c805f89df498bb
image=gaussianart:v0.1.6-b0d91ca58b51
[[ $(git -C "$root" rev-parse "$tag^{commit}") == "$commit" ]] || { echo 'Unexpected GaussianArt release tag' >&2; exit 1; }
# Build from tracked tag contents, not the working tree. No private .env or
# untracked credentials are sent to Docker. Use upstream's own Dockerfile.
git -C "$root" archive --format=tar "$commit" | docker build --label "org.opencontainers.image.version=$tag" --label "org.opencontainers.image.revision=$commit" --tag "$image" -
printf 'Built %s\n' "$image"
