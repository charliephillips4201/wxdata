"""Compare regenerated EIA-860 regridded CSVs against reference CSVs."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.eia860 import compare_regridded_dirs  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check regenerated regridded EIA-860 CSVs against a reference folder.",
    )
    parser.add_argument(
        "--staging-dir",
        dest="staging_dir",
        type=Path,
        help="Required. Staging folder containing newly generated regridded CSVs.",
    )
    parser.add_argument("--candidate-dir", dest="staging_dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument(
        "--reference-dir",
        type=Path,
        default=Path("inputs/regridded_points"),
        help="Reference regridded CSV folder. Default: inputs/regridded_points.",
    )
    parser.add_argument(
        "--pattern",
        default="**/*.csv",
        help="Glob pattern inside the staging folder. Default: **/*.csv.",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=1e-9,
        help="Numeric tolerance for exact-ish floating point matches. Default: 1e-9.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/regridded_compare.csv"),
        help="CSV report path. Default: reports/regridded_compare.csv.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Only print the summary, not every failed filename.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.staging_dir is None:
        raise SystemExit("--staging-dir is required.")
    report = compare_regridded_dirs(
        args.staging_dir,
        args.reference_dir,
        pattern=args.pattern,
        numeric_tolerance=args.tolerance,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(args.output, index=False)

    if report.empty:
        print(f"No staged files matched {args.pattern} in {args.staging_dir}")
        print(f"Wrote empty report: {args.output}")
        return 1

    ok = report["data_match"].astype(bool)
    failed = report.loc[~ok]
    print(f"Wrote comparison report: {args.output}")
    print(f"Matched {int(ok.sum())} of {len(report)} file(s).")
    if failed.empty:
        return 0
    if args.quiet:
        print(f"{len(failed)} file(s) need attention. See the CSV report for details.")
        return 1
    print("Files needing attention:")
    for _, row in failed.iterrows():
        print(f"  {row['file']}: {row['detail']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
