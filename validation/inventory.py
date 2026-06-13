"""Write a simple inventory of wxdata inputs and local generated data."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.config import DEFAULT_LOCAL_DATA_ROOT  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inventory wxdata files for validation planning.")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--local-data-root", type=Path, default=DEFAULT_LOCAL_DATA_ROOT)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("reports/validation/inventory"),
    )
    return parser


def _category(path: Path, *, repo_root: Path, local_root: Path) -> str:
    try:
        rel = path.relative_to(repo_root)
        parts = rel.parts
        if parts and parts[0] == "inputs":
            if "verification" in parts:
                return "migrated_reference_input"
            return "production_input"
        if parts and parts[0] == "reports":
            return "repo_report_or_stale_manifest"
        return "repo_file"
    except ValueError:
        pass
    try:
        rel = path.relative_to(local_root)
        parts = rel.parts
        if parts and parts[0] in {"county_weather", "site_weather"}:
            return "weather_h5"
        if parts and parts[0] in {"ba_weather", "ba_load", "site_cf", "ba_cf", "actuals"}:
            return "generated_or_migrated_output"
        if parts and parts[0] == "manifests":
            return "local_manifest"
        return "local_data"
    except ValueError:
        return "unknown"


def _iter_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


def write_inventory(repo_root: Path, local_data_root: Path, output_dir: Path) -> Path:
    rows = []
    for root_name, root in (("repo", repo_root), ("local_data", local_data_root)):
        for path in _iter_files(root):
            rows.append(
                {
                    "root": root_name,
                    "category": _category(path, repo_root=repo_root, local_root=local_data_root),
                    "path": str(path),
                    "suffix": path.suffix.lower(),
                    "bytes": path.stat().st_size,
                }
            )
    frame = pd.DataFrame(rows).sort_values(["root", "category", "path"])
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / "current_inventory.csv"
    frame.to_csv(out_path, index=False)
    return out_path


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out_path = write_inventory(
        repo_root=args.repo_root.resolve(),
        local_data_root=args.local_data_root.resolve(),
        output_dir=args.output_dir,
    )
    print(f"Wrote inventory to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
