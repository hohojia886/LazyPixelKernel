#!/usr/bin/env bash
set -euo pipefail

MANIFEST_REPO="https://android.googlesource.com/kernel/manifest"
COMMON_REPO="https://android.googlesource.com/kernel/common"
MANIFEST_BRANCH=""

usage() {
  cat >&2 <<EOF
Usage: $(basename "$0") [--branch <manifest-branch>]

Modes:
  (default)             Track the newest common-android14-6.1-YYYY-MM branch that has official
                        Google-certified _r* GKI release tags (skips uncertified newly-cut branches)
  --branch <branch>     Manually target a specific AOSP manifest branch (e.g. common-android14-6.1-2026-06)
  --latest-certified    Same as default mode (kept for convenience)

Outputs KEY=VALUE lines (and writes to \$GITHUB_OUTPUT when present).
EOF
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --branch)
      MANIFEST_BRANCH="${2:-}"
      [ -n "$MANIFEST_BRANCH" ] || { echo "ERROR: --branch requires a value" >&2; usage; }
      shift 2
      ;;
    --latest-certified)
      shift
      ;;
    -h|--help) usage ;;
    *) echo "ERROR: Unknown argument: $1" >&2; usage ;;
  esac
done

if [ -z "$MANIFEST_BRANCH" ]; then
  MANIFEST_BRANCH="$(
    python3 - "$MANIFEST_REPO" "$COMMON_REPO" <<'PY'
import re, subprocess, sys

manifest_repo, common_repo = sys.argv[1:3]
heads_out = subprocess.check_output(
    ["git", "ls-remote", "--heads", manifest_repo, "refs/heads/common-android14-6.1-20*"],
    text=True,
)
tags_out = subprocess.check_output(
    ["git", "ls-remote", "--tags", common_repo, "refs/tags/android14-6.1-20*_r*"],
    text=True,
)

manifest_months = set()
for line in heads_out.splitlines():
    ref = line.split()[-1] if line.split() else ""
    m = re.match(r"^refs/heads/common-android14-6\.1-(20\d{2}-\d{2})$", ref)
    if m:
        manifest_months.add(m.group(1))

certified_months = set()
for line in tags_out.splitlines():
    ref = line.split()[-1] if line.split() else ""
    if ref.endswith("^{}"):
        continue
    m = re.match(r"^refs/tags/android14-6\.1-(20\d{2}-\d{2})_r\d+$", ref)
    if m:
        certified_months.add(m.group(1))

eligible = sorted(manifest_months & certified_months)
if not eligible:
    raise SystemExit("ERROR: Could not find any certified common-android14-6.1-YYYY-MM branch")
print(f"common-android14-6.1-{eligible[-1]}")
PY
  )"
fi

BRANCH_MONTH="${MANIFEST_BRANCH#common-android14-6.1-}"

MANIFEST_URL="https://android.googlesource.com/kernel/manifest/+/refs/heads/${MANIFEST_BRANCH}/default.xml?format=TEXT"
MANIFEST_B64="$(curl -fsSL "$MANIFEST_URL")"
MANIFEST_XML="$(printf '%s' "$MANIFEST_B64" | base64 -d)"

COMMON_REV="$(
  python3 - "$MANIFEST_XML" <<'PY'
import sys
import xml.etree.ElementTree as ET

root = ET.fromstring(sys.argv[1])
for proj in root.findall("project"):
    if proj.attrib.get("path") == "common":
        rev = proj.attrib.get("revision") or proj.attrib.get("upstream") or ""
        if not rev:
            raise SystemExit("ERROR: common project has no revision attribute")
        print(rev)
        raise SystemExit(0)
raise SystemExit("ERROR: <project path='common'> not found in manifest")
PY
)"

if [[ "$COMMON_REV" =~ ^[0-9a-f]{40}$ ]]; then
  COMMON_SHA="$COMMON_REV"
else
  COMMON_SHA="$(
    git ls-remote "$COMMON_REPO" "refs/heads/${COMMON_REV}" \
      | awk 'NR==1 {print $1}'
  )"
  if [ -z "$COMMON_SHA" ]; then
    COMMON_SHA="$(
      git ls-remote "$COMMON_REPO" "refs/tags/${COMMON_REV}^{}" "refs/tags/${COMMON_REV}" \
        | awk 'NR==1 {print $1}'
    )"
  fi
fi

if [[ ! "$COMMON_SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "ERROR: Failed to resolve 40-char commit SHA for common revision '$COMMON_REV'" >&2
  exit 1
fi

MAKEFILE_URL="https://android.googlesource.com/kernel/common/+/${COMMON_SHA}/Makefile?format=TEXT"
MAKEFILE_B64="$(curl -fsSL "$MAKEFILE_URL")"
MAKEFILE_TXT="$(printf '%s' "$MAKEFILE_B64" | base64 -d)"

KVER="$(
  printf '%s\n' "$MAKEFILE_TXT" | awk -F= '
    /^VERSION[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); v=$2}
    /^PATCHLEVEL[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); p=$2}
    /^SUBLEVEL[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); s=$2}
    END{
      if (v=="" || p=="" || s=="") exit 1;
      printf "%s.%s.%s\n", v, p, s
    }
  '
)"

LATEST_CERTIFIED_TAG="$(
  git ls-remote --tags "$COMMON_REPO" "refs/tags/android14-6.1-${BRANCH_MONTH}_r*" \
    | awk '{print $2}' \
    | grep -v '\^{}$' \
    | sed 's#^refs/tags/##' \
    | sort -V \
    | tail -n1 || true
)"
[ -n "$LATEST_CERTIFIED_TAG" ] || LATEST_CERTIFIED_TAG="none"

COMMON_SHORT="${COMMON_SHA:0:12}"
RELEASE_TAG="v${KVER}-${BRANCH_MONTH}-${COMMON_SHA:0:8}"

emit() {
  local key="$1"
  local val="$2"
  echo "${key}=${val}"
  if [ -n "${GITHUB_OUTPUT:-}" ]; then
    echo "${key}=${val}" >> "$GITHUB_OUTPUT"
  fi
}

emit "manifest_branch"      "$MANIFEST_BRANCH"
emit "branch_month"         "$BRANCH_MONTH"
emit "common_rev"           "$COMMON_REV"
emit "common_sha"           "$COMMON_SHA"
emit "common_short"         "$COMMON_SHORT"
emit "kver"                 "$KVER"
emit "latest_certified_tag" "$LATEST_CERTIFIED_TAG"
emit "release_tag"          "$RELEASE_TAG"
