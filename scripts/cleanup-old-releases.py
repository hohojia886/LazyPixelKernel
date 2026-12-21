#!/usr/bin/env python3
"""Keep only the newest published release per kernel version and remove older ones."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from typing import Any

TAG_PATTERN = re.compile(
    r"^v(?P<kver>\d+\.\d+\.\d+)-(?P<month>\d{4}-\d{2})-r(?P<rev>\d+)(?:-b(?P<build>\d+))?$"
)


def parse_release_tag(tag: str) -> dict[str, Any] | None:
    match = TAG_PATTERN.match(tag)
    if not match:
        return None
    return {
        "tag": tag,
        "kver": match.group("kver"),
        "month": match.group("month"),
        "rev": int(match.group("rev")),
        "build": int(match.group("build") or 0),
    }


def plan_cleanup(releases: list[dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    """Return (keep_tags, delete_tags, skipped_tags)."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    skipped: list[str] = []

    for rel in releases:
        tag = rel.get("tagName", "")
        if rel.get("isDraft", False):
            skipped.append(f"{tag} (draft)")
            continue
        parsed = parse_release_tag(tag)
        if parsed is None:
            skipped.append(f"{tag} (non-standard)")
            continue
        groups[parsed["kver"]].append(parsed)

    keep: list[str] = []
    delete: list[str] = []

    for kver in sorted(groups.keys(), key=lambda v: tuple(int(p) for p in v.split(".")), reverse=True):
        items = sorted(
            groups[kver],
            key=lambda x: (x["month"], x["rev"], x["build"]),
            reverse=True,
        )
        keep.append(items[0]["tag"])
        delete.extend(item["tag"] for item in items[1:])

    return keep, delete, skipped


def write_summary(keep: list[str], delete: list[str], skipped: list[str], dry_run: bool) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    mode = "dry-run" if dry_run else "applied"
    lines = [
        f"### Release Cleanup ({mode})",
        "",
        f"- **Kept ({len(keep)}):** " + (", ".join(f"`{t}`" for t in keep) if keep else "none"),
        f"- **Deleted ({len(delete)}):** " + (", ".join(f"`{t}`" for t in delete) if delete else "none"),
    ]
    if skipped:
        lines.append(f"- **Skipped ({len(skipped)}):** " + ", ".join(f"`{s}`" for s in skipped))
    with open(summary_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--limit", type=int, default=200, help="Max releases to fetch")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without deleting")
    args = parser.parse_args()

    out = subprocess.check_output(
        [
            "gh",
            "release",
            "list",
            "--repo",
            args.repo,
            "--limit",
            str(args.limit),
            "--json",
            "tagName,isDraft,isLatest",
        ],
        text=True,
    )
    releases = json.loads(out)
    keep, delete, skipped = plan_cleanup(releases)

    print(f"Kept ({len(keep)}): {keep}")
    print(f"To delete ({len(delete)}): {delete}")
    if skipped:
        print(f"Skipped ({len(skipped)}): {skipped}")

    if args.dry_run:
        write_summary(keep, delete, skipped, dry_run=True)
        return 0

    for tag in delete:
        print(f"Deleting release: {tag}")
        subprocess.run(
            ["gh", "release", "delete", tag, "--repo", args.repo, "--yes"],
            check=True,
        )
        print(f"Deleting tag ref: {tag}")
        res = subprocess.run(
            ["gh", "api", "-X", "DELETE", f"repos/{args.repo}/git/refs/tags/{tag}"],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            if "404" in res.stderr or "Reference does not exist" in res.stderr:
                print(f"Tag ref already absent: {tag}")
            else:
                sys.stderr.write(res.stderr)
                return res.returncode

    write_summary(keep, delete, skipped, dry_run=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
