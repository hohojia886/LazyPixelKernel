#!/usr/bin/env bash
set -euo pipefail

MANIFEST_REPO="https://android.googlesource.com/kernel/manifest"
COMMON_REPO="https://android.googlesource.com/kernel/common"
SERIES="android14-6.1"
WINDOW="1"
MANIFEST_BRANCH=""
OUTPUT_JSON="0"

usage() {
  cat >&2 <<EOF
Usage: $(basename "$0") [options]

Options:
  --series <series>     Kernel series prefix (default: android14-6.1)
  --window <N>          Number of latest certified YYYY-MM branches to resolve (default: 1)
  --branch <branch>     Manually target a specific AOSP manifest branch
                        (e.g. common-android14-6.1-2026-06; overrides --window)
  --json                Emit resolved target objects as a JSON array
  --latest-certified    Accepted for backward compatibility (default behavior)
  -h, --help            Show this help message

Without --json, prints KEY=VALUE lines for the newest resolved target
(and writes to \$GITHUB_OUTPUT when present).
EOF
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --series)
      SERIES="${2:-}"
      [ -n "$SERIES" ] || { echo "ERROR: --series requires a value" >&2; usage; }
      shift 2
      ;;
    --window)
      WINDOW="${2:-}"
      [[ "$WINDOW" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: --window must be a positive integer" >&2; usage; }
      shift 2
      ;;
    --branch)
      MANIFEST_BRANCH="${2:-}"
      [ -n "$MANIFEST_BRANCH" ] || { echo "ERROR: --branch requires a value" >&2; usage; }
      shift 2
      ;;
    --json)
      OUTPUT_JSON="1"
      shift
      ;;
    --latest-certified)
      shift
      ;;
    -h|--help)
      usage
      ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      usage
      ;;
  esac
done

RESULTS_JSON="$(
  python3 - "$MANIFEST_REPO" "$COMMON_REPO" "$SERIES" "$WINDOW" "$MANIFEST_BRANCH" <<'PY'
import base64
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

manifest_repo, common_repo, series, window_str, override_branch = sys.argv[1:6]
window = int(window_str)

heads_out = subprocess.check_output(
    ["git", "ls-remote", "--heads", manifest_repo, f"refs/heads/common-{series}-20*"],
    text=True,
)
tags_out = subprocess.check_output(
    ["git", "ls-remote", "--tags", common_repo, f"refs/tags/{series}-20*_r*"],
    text=True,
)

manifest_pat = re.compile(rf"^refs/heads/common-{re.escape(series)}-(20\d{{2}}-\d{{2}})$")
manifest_months: set[str] = set()
for line in heads_out.splitlines():
    parts = line.split()
    if len(parts) < 2:
        continue
    m = manifest_pat.match(parts[1])
    if m:
        manifest_months.add(m.group(1))

direct_shas: dict[str, str] = {}
peeled_shas: dict[str, str] = {}
peel_pat = re.compile(rf"^refs/tags/({re.escape(series)}-(20\d{{2}}-\d{{2}})_r(\d+))(?:\^\{{}})?$")
tag_meta: dict[str, tuple[str, int]] = {}
for line in tags_out.splitlines():
    parts = line.split()
    if len(parts) < 2:
        continue
    sha, ref = parts[0], parts[1]
    m = peel_pat.match(ref)
    if not m:
        continue
    tag_name, month, rev_num = m.group(1), m.group(2), int(m.group(3))
    tag_meta[tag_name] = (month, rev_num)
    if ref.endswith("^{}"):
        peeled_shas[tag_name] = sha
    else:
        direct_shas[tag_name] = sha

certified_by_month: dict[str, list[tuple[int, str, str]]] = {}
for tag_name, (month, rev_num) in tag_meta.items():
    commit_sha = peeled_shas.get(tag_name) or direct_shas.get(tag_name, "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
        continue
    certified_by_month.setdefault(month, []).append((rev_num, tag_name, commit_sha))

eligible = sorted(manifest_months & set(certified_by_month.keys()))
if not eligible:
    raise SystemExit(f"ERROR: Could not find any certified common-{series}-YYYY-MM branch")

newest_month = eligible[-1]

if override_branch:
    prefix = f"common-{series}-"
    if not override_branch.startswith(prefix):
        raise SystemExit(f"ERROR: Branch '{override_branch}' does not match series '{series}'")
    month = override_branch[len(prefix):]
    if not re.fullmatch(r"20\d{2}-\d{2}", month):
        raise SystemExit(f"ERROR: Branch '{override_branch}' does not end with YYYY-MM")
    if month not in manifest_months:
        raise SystemExit(f"ERROR: Manifest branch '{override_branch}' not found in {manifest_repo}")
    if month not in certified_by_month:
        raise SystemExit(f"ERROR: Branch '{override_branch}' has no certified _r* release tags yet")
    target_months = [month]
else:
    target_months = eligible[-window:]


def fetch_kver(sha: str) -> tuple[str, str]:
    url = f"{common_repo}/+/{sha}/Makefile?format=TEXT"
    b64_data = b""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                b64_data = resp.read()
            break
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(1 << attempt)
                continue
            raise
        except urllib.error.URLError:
            if attempt < 3:
                time.sleep(1 << attempt)
                continue
            raise
    makefile_txt = base64.b64decode(b64_data).decode("utf-8")
    vals: dict[str, str] = {}
    for ln in makefile_txt.splitlines():
        for key in ("VERSION", "PATCHLEVEL", "SUBLEVEL"):
            if re.match(rf"^{key}\s*=", ln):
                vals[key] = ln.split("=", 1)[1].strip()
    if not all(k in vals and vals[k].isdigit() for k in ("VERSION", "PATCHLEVEL", "SUBLEVEL")):
        raise SystemExit(f"ERROR: Failed to parse kernel version from Makefile at {sha}")
    kver = f"{vals['VERSION']}.{vals['PATCHLEVEL']}.{vals['SUBLEVEL']}"
    kmajor = f"{vals['VERSION']}.{vals['PATCHLEVEL']}"
    return kver, kmajor


results = []
for month in target_months:
    rev_num, certified_tag, common_sha = max(certified_by_month[month], key=lambda item: item[0])
    kver, kmajor = fetch_kver(common_sha)
    rev = f"r{rev_num}"
    results.append({
        "series": series,
        "manifest_branch": f"common-{series}-{month}",
        "branch_month": month,
        "certified_tag": certified_tag,
        "rev": rev,
        "common_sha": common_sha,
        "common_short": common_sha[:12],
        "kver": kver,
        "kmajor": kmajor,
        "release_tag": f"v{kver}-{month}-{rev}",
        "zip_name": f"lazy-pixel-kernel-gki-{kver}-{rev}.zip",
        "is_latest_branch": month == newest_month,
    })

print(json.dumps(results))
PY
)"

if [ "$OUTPUT_JSON" = "1" ]; then
  printf '%s\n' "$RESULTS_JSON"
  exit 0
fi

KV_OUTPUT="$(
  python3 - "$RESULTS_JSON" <<'PY'
import json
import sys

items = json.loads(sys.argv[1])
latest = items[-1]
pairs = [
    ("manifest_branch", latest["manifest_branch"]),
    ("branch_month", latest["branch_month"]),
    ("certified_tag", latest["certified_tag"]),
    ("latest_certified_tag", latest["certified_tag"]),
    ("rev", latest["rev"]),
    ("common_sha", latest["common_sha"]),
    ("common_short", latest["common_short"]),
    ("kver", latest["kver"]),
    ("kmajor", latest["kmajor"]),
    ("release_tag", latest["release_tag"]),
    ("zip_name", latest["zip_name"]),
    ("is_latest_branch", "true" if latest["is_latest_branch"] else "false"),
]
for k, v in pairs:
    print(f"{k}={v}")
PY
)"

printf '%s\n' "$KV_OUTPUT"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  printf '%s\n' "$KV_OUTPUT" >> "$GITHUB_OUTPUT"
fi
