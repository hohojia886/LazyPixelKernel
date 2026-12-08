#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ANYKERNEL_IN="$SCRIPT_DIR/anykernel.sh.in"

KERNEL_TREE=""
KERNEL_IMAGE=""
OUT_DIR=""
CACHE_DIR="/tmp/pkg_cache"

AK3_URL="https://github.com/osm0sis/AnyKernel3/archive/refs/heads/master.tar.gz"
MAGISK_URL="https://github.com/topjohnwu/Magisk/releases/download/v31.0/Magisk-v31.0.apk"

usage() {
  cat >&2 <<EOF
Usage: $(basename "$0") [options]
  --kernel-tree <dir>   Path to AOSP kernel tree (default: auto-detected if common/Makefile exists)
  --image <path>        Path to built Image (default: <kernel-tree>/bazel-bin/common/kernel_aarch64/Image)
  --out-dir <dir>       Output directory (default: <kernel-tree>/out in kernel tree, else \$PWD/out)
  --cache-dir <dir>     Download cache directory (default: /tmp/pkg_cache)
EOF
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --kernel-tree) KERNEL_TREE="$2"; shift 2 ;;
    --image)       KERNEL_IMAGE="$2"; shift 2 ;;
    --out-dir)     OUT_DIR="$2"; shift 2 ;;
    --cache-dir)   CACHE_DIR="$2"; shift 2 ;;
    -h|--help)     usage ;;
    *) echo "ERROR: Unknown argument: $1" >&2; usage ;;
  esac
done

IN_KERNEL_TREE=0
if [ -z "$KERNEL_TREE" ]; then
  if [ -f "$REPO_ROOT/common/Makefile" ]; then
    KERNEL_TREE="$REPO_ROOT"
    IN_KERNEL_TREE=1
  else
    echo "ERROR: Not inside kernel tree; pass --kernel-tree <dir>." >&2
    exit 1
  fi
fi

KERNEL_MAKEFILE="$KERNEL_TREE/common/Makefile"
[ -n "$KERNEL_IMAGE" ] || KERNEL_IMAGE="$KERNEL_TREE/bazel-bin/common/kernel_aarch64/Image"
if [ -z "$OUT_DIR" ]; then
  if [ "$IN_KERNEL_TREE" = "1" ]; then
    OUT_DIR="$KERNEL_TREE/out"
  else
    OUT_DIR="$PWD/out"
  fi
fi

AK3_TAR="$CACHE_DIR/ak3.tar.gz"
MAGISK_APK="$CACHE_DIR/Magisk-v31.0.apk"

if [ ! -f "$KERNEL_IMAGE" ]; then
  echo "ERROR: Built kernel Image not found at $KERNEL_IMAGE" >&2
  exit 1
fi
if [ ! -f "$ANYKERNEL_IN" ]; then
  echo "ERROR: anykernel.sh.in not found at $ANYKERNEL_IN" >&2
  exit 1
fi
if [ ! -f "$KERNEL_MAKEFILE" ]; then
  echo "ERROR: Kernel Makefile not found at $KERNEL_MAKEFILE" >&2
  exit 1
fi

read_kver() {
  local ver patch sub
  ver="$(awk -F= '/^VERSION[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$KERNEL_MAKEFILE")"
  patch="$(awk -F= '/^PATCHLEVEL[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$KERNEL_MAKEFILE")"
  sub="$(awk -F= '/^SUBLEVEL[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$KERNEL_MAKEFILE")"
  if [[ -z "$ver" || -z "$patch" || -z "$sub" ]]; then
    echo "ERROR: Failed to parse kernel version from $KERNEL_MAKEFILE" >&2
    exit 1
  fi
  echo "${ver}.${patch}.${sub}"
}

KVER="$(read_kver)"
OUT_ZIP="$OUT_DIR/LazyPixelKernel-GKI-${KVER}.zip"
echo "Packaging universal LazyPixelKernel-GKI-${KVER}.zip"

mkdir -p "$CACHE_DIR" "$OUT_DIR"

if [ ! -s "$AK3_TAR" ]; then
  echo "Downloading AnyKernel3 archive..."
  curl -fsSL "$AK3_URL" -o "$AK3_TAR"
fi

if [ ! -s "$MAGISK_APK" ]; then
  echo "Downloading Magisk v31.0 APK..."
  curl -fsSL "$MAGISK_URL" -o "$MAGISK_APK"
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/ak3"
tar -xzf "$AK3_TAR" --strip-components=1 -C "$STAGE/ak3"

# Replace 32-bit AK3 tools with arm64 Magisk v31.0 static binaries and strip unused binaries
rm -rf "$STAGE/ak3/tools/x86" \
       "$STAGE/ak3/tools/arm" \
       "$STAGE/ak3/tools/armeabi-v7a" \
       "$STAGE/ak3/tools/x86_64" \
       "$STAGE/ak3/tools/fec" \
       "$STAGE/ak3/tools/httools_static" \
       "$STAGE/ak3/tools/lptools_static" \
       "$STAGE/ak3/tools/magiskpolicy" \
       "$STAGE/ak3/tools/snapshotupdater_static" \
       "$STAGE/ak3/.git" \
       "$STAGE/ak3/.github" \
       "$STAGE/ak3/modules" \
       "$STAGE/ak3/patch" \
       "$STAGE/ak3/ramdisk" \
       "$STAGE/ak3/README.md" \
       "$STAGE/ak3/anykernel.sh"

unzip -p "$MAGISK_APK" "lib/arm64-v8a/libmagiskboot.so" > "$STAGE/ak3/tools/magiskboot"
unzip -p "$MAGISK_APK" "lib/arm64-v8a/libbusybox.so"   > "$STAGE/ak3/tools/busybox"
chmod 755 "$STAGE/ak3/tools/magiskboot" "$STAGE/ak3/tools/busybox"

for bin in magiskboot busybox; do
  desc="$(file -b "$STAGE/ak3/tools/$bin")"
  if [[ "$desc" != *"ARM aarch64"* || "$desc" != *"statically linked"* ]]; then
    echo "ERROR: Unexpected binary format for tools/$bin: $desc" >&2
    exit 1
  fi
done

cp -f "$KERNEL_IMAGE" "$STAGE/ak3/Image"
(cd "$STAGE/ak3" && sha256sum Image > Image.sha256)

python3 - "$ANYKERNEL_IN" "$STAGE/ak3/anykernel.sh" "$KVER" <<'PY'
import sys
tmpl_path, out_path, kver = sys.argv[1:4]
with open(tmpl_path, "r", encoding="utf-8") as f:
    txt = f.read()
if "@KVER@" not in txt:
    raise SystemExit(f"ERROR: Missing placeholder @KVER@ in {tmpl_path}")
txt = txt.replace("@KVER@", kver)
if "@KVER@" in txt:
    raise SystemExit(f"ERROR: Unreplaced placeholder @KVER@ in {out_path}")
with open(out_path, "w", encoding="utf-8") as f:
    f.write(txt)
PY

chmod 755 "$STAGE/ak3/anykernel.sh"
bash -n "$STAGE/ak3/anykernel.sh"

rm -f "$OUT_ZIP" "$OUT_ZIP.sha256"
if command -v zip >/dev/null 2>&1; then
  (cd "$STAGE/ak3" && zip -r9 "$OUT_ZIP" .)
else
  python3 - "$STAGE/ak3" "$OUT_ZIP" <<'PY'
import os, sys, zipfile
src, dst = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for root, dirs, files in os.walk(src):
        dirs.sort()
        files.sort()
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, src)
            zf.write(full, rel)
PY
fi

(cd "$OUT_DIR" && sha256sum "$(basename "$OUT_ZIP")" > "$(basename "$OUT_ZIP").sha256" && sha256sum -c "$(basename "$OUT_ZIP").sha256")
echo "Created $OUT_ZIP"
ls -lh "$OUT_ZIP" "$OUT_ZIP.sha256"
