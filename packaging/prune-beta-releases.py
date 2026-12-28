#!/usr/bin/env python3
"""Prune superseded GitHub beta pre-releases after publishing a release.

Policy:
- When a **stable** release ``vX.Y.Z`` is published, delete all pre-releases
  whose base SemVer ``(major, minor, patch)`` is ``<= (X, Y, Z)``.
- When a **beta** pre-release ``vX.Y.Z-beta.N`` is published, keep only the
  newest ``--keep-betas`` (default: 2) pre-releases for base ``vX.Y.Z`` and
  delete older ``vX.Y.Z-*`` pre-releases.
- Never deletes stable releases, draft releases, ``current_tag``, or git tags
  (respects repository tag-deletion protection rulesets).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from typing import Any

_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-(.+))?$")
_PRERELEASE_NUM_RE = re.compile(r"(\d+)$")


def parse_tag(tag: str) -> tuple[tuple[int, int, int], str | None] | None:
    """Parse ``vX.Y.Z`` or ``vX.Y.Z-suffix`` into ``((X, Y, Z), suffix)``."""
    m = _TAG_RE.match(tag.strip())
    if not m:
        return None
    base = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return base, m.group(4)


def _prerelease_sort_key(tag: str) -> tuple[int, str]:
    parsed = parse_tag(tag)
    suffix = (parsed[1] if parsed and parsed[1] else "")
    m = _PRERELEASE_NUM_RE.search(suffix)
    return (int(m.group(1)) if m else -1, suffix)


def select_releases_to_prune(
    releases: list[dict[str, Any]],
    current_tag: str,
    *,
    is_prerelease: bool | None = None,
    keep_betas: int = 2,
) -> list[str]:
    """Return pre-release tag names that should be deleted."""
    parsed_cur = parse_tag(current_tag)
    if parsed_cur is None:
        return []
    cur_base, cur_suffix = parsed_cur
    if is_prerelease is None:
        is_prerelease = cur_suffix is not None

    keep_count = max(1, int(keep_betas))

    if not is_prerelease:
        to_delete: list[str] = []
        for rel in releases:
            if not rel.get("isPrerelease") or rel.get("isDraft"):
                continue
            tag = str(rel.get("tagName") or "")
            if not tag or tag == current_tag:
                continue
            parsed = parse_tag(tag)
            if parsed is None or parsed[1] is None:
                continue
            if parsed[0] <= cur_base:
                to_delete.append(tag)
        return to_delete

    same_base_betas: list[str] = []
    for rel in releases:
        if not rel.get("isPrerelease") or rel.get("isDraft"):
            continue
        tag = str(rel.get("tagName") or "")
        if not tag:
            continue
        parsed = parse_tag(tag)
        if parsed is None or parsed[1] is None:
            continue
        if parsed[0] == cur_base:
            same_base_betas.append(tag)

    same_base_betas.sort(key=_prerelease_sort_key, reverse=True)
    kept = set(same_base_betas[:keep_count])
    kept.add(current_tag)
    return [tag for tag in same_base_betas if tag not in kept]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prune superseded beta GitHub Releases.")
    parser.add_argument("--tag", required=True, help="Newly published release tag (e.g. v2.0.3 or v2.0.3-beta.3)")
    parser.add_argument("--repo", required=True, help="GitHub repository in owner/name format")
    parser.add_argument("--prerelease", choices=["true", "false"], default=None, help="Explicit prerelease flag")
    parser.add_argument("--keep-betas", type=int, default=2, help="Max beta releases to keep per version cycle")
    parser.add_argument("--dry-run", action="store_true", help="Print tags that would be deleted without deleting")
    args = parser.parse_args(argv)

    is_pre = None if args.prerelease is None else (args.prerelease == "true")

    raw = subprocess.check_output(
        [
            "gh",
            "release",
            "list",
            "--repo",
            args.repo,
            "--limit",
            "200",
            "--json",
            "tagName,isPrerelease,isDraft",
        ],
        text=True,
    )
    releases = json.loads(raw)
    targets = select_releases_to_prune(
        releases,
        args.tag,
        is_prerelease=is_pre,
        keep_betas=args.keep_betas,
    )

    if not targets:
        print(f"No superseded beta releases to prune for {args.tag}.")
        return 0

    for tag in targets:
        if args.dry_run:
            print(f"[dry-run] Would delete GitHub Release: {tag}")
            continue
        print(f"Pruning superseded beta GitHub Release: {tag}")
        subprocess.run(
            ["gh", "release", "delete", tag, "--repo", args.repo, "-y"],
            check=True,
        )

    print(f"Pruned {len(targets)} superseded beta release(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
