#!/usr/bin/env python3
"""Vendor the agent skills pinned in scripts/skills.json into .claude/skills/.

A skill is a set of instructions an agent follows in this repository, so each
one is pinned to a commit rather than to a tag, which can be moved. To update a
skill, read the upstream diff, change its "version" and "commit", run
`make sync-skills` and review the result like any other change.

Existing copies of the pinned skills are replaced; other skills are left alone.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCK = REPO_ROOT / "scripts" / "skills.json"
SKILLS = REPO_ROOT / ".claude" / "skills"


def git(directory: Path, *arguments: str) -> None:
    subprocess.run(["git", "-C", str(directory), *arguments], check=True)


def sync(skill: dict[str, str]) -> None:
    name, commit = skill["name"], skill["commit"]
    if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError(f"{name}: invalid name, or commit is not a full hash")
    SKILLS.mkdir(parents=True, exist_ok=True)
    # Staged next to the target, so that the final move is a rename.
    with tempfile.TemporaryDirectory(dir=SKILLS, prefix=".sync-") as directory:
        checkout = Path(directory) / "checkout"
        checkout.mkdir()
        git(checkout, "init", "--quiet")
        git(checkout, "fetch", "--quiet", "--depth", "1", skill["repository"], commit)
        git(checkout, "checkout", "--quiet", "FETCH_HEAD", "--", skill["path"], "LICENSE")
        source = checkout / skill["path"]
        if not (source / "SKILL.md").is_file():
            raise RuntimeError(f"{name}: no SKILL.md in {skill['path']}")
        if any(path.is_symlink() for path in source.rglob("*")):
            raise RuntimeError(f"{name}: refusing to vendor symbolic links")
        shutil.copyfile(checkout / "LICENSE", source / "LICENSE")
        target = SKILLS / name
        if target.exists():
            target.rename(Path(directory) / "previous")
        source.rename(target)
    print(f"{name}: {skill['version']} ({commit[:12]})")


def main() -> int:
    try:
        for skill in json.loads(LOCK.read_text(encoding="utf-8")):
            sync(skill)
    except (RuntimeError, OSError, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
