"""Check that generated local artifacts are not present in the repo tree."""

from __future__ import annotations

import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DISALLOWED_PATHS = (
    "notebooks",
    "release",
    "reports",
    "validation_outputs",
    "paper_data/notebook_outputs",
    ".pytest_cache",
    ".ruff_cache",
    "tmp_pytest",
)


def git_tracked_files() -> set[str]:
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return {line.replace("\\", "/") for line in result.stdout.splitlines() if line.strip()}


def main() -> int:
    tracked = git_tracked_files()
    failures: list[str] = []
    for rel in DISALLOWED_PATHS:
        path = REPO_ROOT / rel
        if path.exists():
            failures.append(f"generated path exists: {rel}")
        prefix = rel.rstrip("/") + "/"
        tracked_matches = sorted(name for name in tracked if name == rel or name.startswith(prefix))
        if tracked_matches:
            failures.append(f"generated path is tracked: {rel} ({len(tracked_matches)} file(s))")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("Repo hygiene check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
