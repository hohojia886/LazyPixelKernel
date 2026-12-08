#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $(basename "$0") <common-dir> <patches-dir>" >&2
  exit 2
fi

COMMON_DIR="$(cd "$1" && pwd)"
PATCHES_DIR="$(cd "$2" && pwd)"

if [ ! -d "$COMMON_DIR/.git" ] && [ ! -f "$COMMON_DIR/.git" ]; then
  echo "ERROR: '$COMMON_DIR' is not a git repository or worktree" >&2
  exit 1
fi

mapfile -t PATCHES < <(LC_ALL=C find "$PATCHES_DIR" -maxdepth 1 -type f -name '*.patch' | LC_ALL=C sort)
if [ "${#PATCHES[@]}" -eq 0 ]; then
  echo "ERROR: No .patch files found in '$PATCHES_DIR'" >&2
  exit 1
fi

if ! git -C "$COMMON_DIR" config user.name >/dev/null 2>&1; then
  git -C "$COMMON_DIR" config user.name "LazyPixelKernel Builder"
fi
if ! git -C "$COMMON_DIR" config user.email >/dev/null 2>&1; then
  git -C "$COMMON_DIR" config user.email "builder@localhost"
fi

echo "Applying ${#PATCHES[@]} patches to $COMMON_DIR ..."
for patch in "${PATCHES[@]}"; do
  echo "  -> $(basename "$patch")"
  if ! git -C "$COMMON_DIR" am --3way "$patch"; then
    echo "ERROR: Failed to apply patch: $patch" >&2
    git -C "$COMMON_DIR" am --abort || true
    exit 1
  fi
done

DIRTY="$(git -C "$COMMON_DIR" status --porcelain)"
if [ -n "$DIRTY" ]; then
  echo "ERROR: Working tree dirty after applying patches:" >&2
  echo "$DIRTY" >&2
  exit 1
fi

echo "Applied patches successfully:"
git -C "$COMMON_DIR" log -n "${#PATCHES[@]}" --oneline
