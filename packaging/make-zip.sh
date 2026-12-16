#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ANYKERNEL_IN="$SCRIPT_DIR/anykernel.sh.in"

KERNEL_TREE=""
KERNEL_IMAGE=""
OUT_DIR=""
CACHE_DIR="/tmp/pkg_cache"
REV_ARG=""

AK3_COMMIT="41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1"
AK3_URL="https://github.com/osm0sis/AnyKernel3/archive/${AK3_COMMIT}.tar.gz"
AK3_SHA256="792b37fec7d1221570a4f1deb777a2d2cb8261596b1465a70bd7abfb30e268a2"

MAGISK_VERSION="v31.0"
MAGISK_URL="https://github.com/topjohnwu/Magisk/releases/download/${MAGISK_VERSION}/Magisk-${MAGISK_VERSION}.apk"
MAGISK_SHA256="2c8a488b9a5293e578e95ae4f07e3c57aba4feec4a52ca4dd852a2692d6dd4e8"

usage() {
  cat >&2 <<EOF
Usage: $(basename "$0") [options]
  --kernel-tree <dir>   Path to AOSP kernel tree (default: auto-detected if common/Makefile exists)
  --image <path>        Path to built Image (default: <kernel-tree>/bazel-bin/common/kernel_aarch64/Image)
  --out-dir <dir>       Output directory (default: <kernel-tree>/out in kernel tree, else \$PWD/out)
  --cache-dir <dir>     Download cache directory (default: /tmp/pkg_cache)
  --rev <rev>           Certified revision suffix (e.g. r22, 22, or android14-6.1-2026-06_r22)
EOF
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --kernel-tree) KERNEL_TREE="${2:-}"; [ -n "$KERNEL_TREE" ] || usage; shift 2 ;;
    --image)       KERNEL_IMAGE="${2:-}"; [ -n "$KERNEL_IMAGE" ] || usage; shift 2 ;;
    --out-dir)     OUT_DIR="${2:-}"; [ -n "$OUT_DIR" ] || usage; shift 2 ;;
    --cache-dir)   CACHE_DIR="${2:-}"; [ -n "$CACHE_DIR" ] || usage; shift 2 ;;
    --rev)         REV_ARG="${2:-}"; [ -n "$REV_ARG" ] || usage; shift 2 ;;
    -h|--help)     usage ;;
    *) echo "ERROR: Unknown argument: $1" >&2; usage ;;
  esac
done

REV=""
REV_SUFFIX=""
if [ -n "$REV_ARG" ]; then
  rev_lc="${REV_ARG,,}"
  if [[ "$rev_lc" =~ ^([0-9]+)$ ]]; then
    REV="r${BASH_REMATCH[1]}"
  elif [[ "$rev_lc" =~ _?(r[0-9]+)$ ]]; then
    REV="${BASH_REMATCH[1]}"
  else
    echo "ERROR: Invalid --rev value '$REV_ARG' (expected e.g. r22, 22, or *_r22)" >&2
    exit 2
  fi
  REV_SUFFIX="-${REV}"
fi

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

AK3_TAR="$CACHE_DIR/ak3-${AK3_COMMIT:0:12}.tar.gz"
MAGISK_APK="$CACHE_DIR/Magisk-${MAGISK_VERSION}.apk"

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

verify_sha256() {
  local file="$1"
  local expected="$2"
  local label="$3"
  local actual
  if [ ! -s "$file" ]; then
    echo "ERROR: Missing or empty $label at $file" >&2
    exit 1
  fi
  actual="$(sha256sum "$file" | awk '{print $1}')"
  if [ "$actual" != "$expected" ]; then
    echo "ERROR: SHA256 mismatch for $label ($file): expected $expected, got $actual" >&2
    rm -f "$file"
    exit 1
  fi
  echo "Verified $label SHA256: $actual"
}

KVER="$(read_kver)"
KMAJOR="${KVER%.*}"

case "$KMAJOR" in
  6.1)
    DEVICES="panther cheetah lynx gs201 husky shiba akita zuma komodo caiman tokay comet tegu zumapro"
    SUPPORTED_LABEL="Pixel 7 (gs201), Pixel 8 (zuma), and Pixel 9 (zumapro) series"
    ;;
  *)
    echo "ERROR: Unsupported kernel major.minor version '$KMAJOR' (from $KVER)" >&2
    exit 1
    ;;
esac

ZIP_BASENAME="lazy-pixel-kernel-gki-${KVER}${REV_SUFFIX}.zip"
OUT_ZIP="$OUT_DIR/$ZIP_BASENAME"
echo "Packaging universal $ZIP_BASENAME ($SUPPORTED_LABEL)"

mkdir -p "$CACHE_DIR" "$OUT_DIR"

if [ ! -s "$AK3_TAR" ]; then
  echo "Downloading AnyKernel3 (${AK3_COMMIT:0:12})..."
  curl -fsSL "$AK3_URL" -o "${AK3_TAR}.tmp"
  mv -f "${AK3_TAR}.tmp" "$AK3_TAR"
fi
verify_sha256 "$AK3_TAR" "$AK3_SHA256" "AnyKernel3 (${AK3_COMMIT:0:12})"

if [ ! -s "$MAGISK_APK" ]; then
  echo "Downloading Magisk ${MAGISK_VERSION} APK..."
  curl -fsSL "$MAGISK_URL" -o "${MAGISK_APK}.tmp"
  mv -f "${MAGISK_APK}.tmp" "$MAGISK_APK"
fi
verify_sha256 "$MAGISK_APK" "$MAGISK_SHA256" "Magisk ${MAGISK_VERSION} APK"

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

python3 - "$ANYKERNEL_IN" "$STAGE/ak3/anykernel.sh" "$KVER" "$KMAJOR" "$REV_SUFFIX" "$DEVICES" "$SUPPORTED_LABEL" <<'PY'
import re
import sys

tmpl_path, out_path, kver, kmajor, rev_suffix, devices_str, supported_label = sys.argv[1:8]
devices = devices_str.split()
if not devices:
    raise SystemExit("ERROR: Empty device list")

device_props = "\n".join(f"device.name{i}={dev}" for i, dev in enumerate(devices, start=1))
hw_case = "|".join(devices)

with open(tmpl_path, "r", encoding="utf-8") as f:
    txt = f.read()

replacements = {
    "@KVER@": kver,
    "@KMAJOR@": kmajor,
    "@REV_SUFFIX@": rev_suffix,
    "@DEVICE_PROPERTIES@": device_props,
    "@HW_CASE@": hw_case,
    "@SUPPORTED_LABEL@": supported_label,
}
for token, val in replacements.items():
    if token not in txt:
        raise SystemExit(f"ERROR: Missing placeholder {token} in {tmpl_path}")
    txt = txt.replace(token, val)

leftover = re.findall(r"@[A-Z0-9_]+@", txt)
if leftover:
    raise SystemExit(f"ERROR: Unreplaced placeholder(s) {leftover} in {out_path}")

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
