"""Merge raw EIA-860 plant/generator workbooks into BA-level CSVs."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.eia860 import (  # noqa: E402
    default_eia_root,
    merge_plant_generator_frames,
    parse_ba_list,
    read_eia860_workbooks,
    write_filtered_ba_files,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create one filtered wind/solar EIA-860 CSV per BA.",
    )
    parser.add_argument("--year", type=int, required=True, help="EIA-860 year, for example 2022.")
    parser.add_argument(
        "--status",
        default="Operable",
        help="Generator workbook sheet/status to read. Default: Operable.",
    )
    parser.add_argument(
        "--eia-root",
        type=Path,
        help=(
            "Folder containing 2___Plant_Y{year}.xlsx and 3_1_Generator_Y{year}.xlsx. "
            "Default: inputs/eia860/raw/{year}."
        ),
    )
    parser.add_argument(
        "--ba",
        action="append",
        help="BA code to write. Repeat this flag or pass a comma list. Omit for all BAs.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("inputs/eia860/filtered"),
        help="Folder for filtered BA CSVs. Default: inputs/eia860/filtered.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    eia_root = args.eia_root or default_eia_root(args.year)
    ba_codes = parse_ba_list(args.ba)

    print(f"Reading EIA-860 {args.status} workbooks from {eia_root}")
    plants, generators = read_eia860_workbooks(eia_root, args.year, args.status)
    merged = merge_plant_generator_frames(plants, generators, status=args.status)
    written = write_filtered_ba_files(
        merged,
        year=args.year,
        status=args.status,
        ba_codes=ba_codes,
        output_dir=args.output_dir,
    )

    for path in written:
        print(path)
    print(f"Wrote {len(written)} filtered EIA-860 BA CSV(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
