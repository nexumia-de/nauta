#!/usr/bin/env bash
# Build the sync service's image for amd64 and arm64
# (.github/workflows/sync-service.yml):
#   server/build-image.sh <image name> [--push]
# The tag is VERSION of server/nauta_sync; on a git tag in CI the two
# must agree.
set -euo pipefail
cd "$(dirname "$0")/.."
image=$1
shift
version=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' server/nauta_sync/__init__.py)
[ -n "$version" ] || { echo "::error::No VERSION in server/nauta_sync/__init__.py"; exit 1; }
if [ "${GITHUB_REF_TYPE:-}" = tag ] && [ "$GITHUB_REF_NAME" != "sync-v$version" ]; then
  echo "::error::Tag $GITHUB_REF_NAME does not match VERSION $version"
  exit 1
fi
# BuildKit pinned in .github/buildkit/Dockerfile (Dependabot).
buildkit=$(sed -n 's/^FROM //p' .github/buildkit/Dockerfile)
[ -n "$buildkit" ] || { echo "::error::No FROM in .github/buildkit/Dockerfile"; exit 1; }
docker buildx create --use --name nauta-sync --driver-opt "image=$buildkit"
docker buildx build --platform linux/amd64,linux/arm64 -t "$image:$version" "$@" server
