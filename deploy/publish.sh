#!/usr/bin/env bash
# Build & push a MULTI-ARCH image so the container runs NATIVELY for everyone:
#   linux/amd64  → Intel / most cloud & CI
#   linux/arm64  → Apple Silicon, ARM servers
# No emulation for anyone, and none of the macOS-host crashes (xet / faiss+torch
# OpenMP / MPS) can happen inside the Linux image.
#
# Usage:
#   IMAGE=<registry>/<name> ./deploy/publish.sh [tag]
#   e.g.  IMAGE=docker.io/youruser/rag-pipeline ./deploy/publish.sh v1
#
# buildx builds in an isolated builder and pushes straight to the registry, so a
# flaky LOCAL image store (e.g. Docker on an external drive) doesn't block publishing.
set -euo pipefail

IMAGE="${IMAGE:?set IMAGE=<registry>/<name>, e.g. IMAGE=youruser/rag-pipeline}"
TAG="${1:-latest}"
cd "$(dirname "$0")/.."          # repo root = the build context

# one-time: a builder capable of multi-arch (creates it if missing)
if ! docker buildx inspect ragbuilder >/dev/null 2>&1; then
  docker buildx create --name ragbuilder --driver docker-container --use
fi
docker buildx use ragbuilder

echo "Building $IMAGE:$TAG for linux/amd64 + linux/arm64 and pushing…"
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  -f deploy/Dockerfile \
  -t "$IMAGE:$TAG" \
  --push \
  .

echo "✅ pushed $IMAGE:$TAG (amd64 + arm64)"
echo "Users pull it in compose with:  image: $IMAGE:$TAG   (drop the build: block)"
