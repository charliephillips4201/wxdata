"""Convenience runner for the EIA-860 merge, regrid, and compare scripts."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.eia860 import DEFAULT_SOURCE_SPECS  # noqa: E402
from wxdata.resource_registry import SUP3RCC_MODEL_SPECS  # noqa: E402


@dataclass(frozen=True)
class RegridJob:
    """One concrete regridding command to run."""

    sources: tuple[str, ...]
    climate_model: str | None = None
    source_label: str | None = None
    grid_year: int | None = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the readable EIA-860 preprocessing scripts in order.",
    )
    parser.add_argument("--year", type=int, required=True, help="EIA-860 year, for example 2022.")
    parser.add_argument("--status", default="Operable", help="Generator status. Default: Operable.")
    parser.add_argument("--eia-root", type=Path, help="Raw EIA-860 workbook folder.")
    parser.add_argument("--ba", action="append", help="BA code. Repeat or comma-separate.")
    parser.add_argument("--source", action="append", help="Resource source. Repeat or comma-separate.")
    parser.add_argument(
        "--all-sources",
        action="store_true",
        help=(
            "Regrid wtk,bchrrr,nsrdb plus sup3rcc_wind/sup3rcc_solar for every "
            "confirmed Sup3RCC model/version."
        ),
    )
    parser.add_argument(
        "--all-sup3rcc",
        action="store_true",
        help="Regrid sup3rcc_wind and sup3rcc_solar for every confirmed Sup3RCC model/version.",
    )
    parser.add_argument(
        "--filtered-dir",
        type=Path,
        default=Path("inputs/eia860/filtered"),
        help="Filtered EIA-860 output/input folder.",
    )
    parser.add_argument(
        "--staging-dir",
        dest="staging_dir",
        type=Path,
        default=Path("reports/eia860_regridded_candidate"),
        help=(
            "Staging folder for regenerated regridded CSVs. Files here are not "
            "used by wxdata downloads until they are promoted to inputs/regridded_points. "
            "Default: reports/eia860_regridded_candidate."
        ),
    )
    parser.add_argument("--candidate-dir", dest="staging_dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument(
        "--reference-dir",
        type=Path,
        default=Path("inputs/regridded_points"),
        help="Reference regridded CSV folder.",
    )
    parser.add_argument(
        "--fips-csv",
        type=Path,
        default=Path("inputs/fips/state_and_county_fips_codes.csv"),
        help="State/county FIPS lookup CSV.",
    )
    parser.add_argument(
        "--miso-lrz-shapefile",
        type=Path,
        default=Path("inputs/shapefiles/miso_lrz"),
        help="MISO LRZ shapefile or folder. Default: inputs/shapefiles/miso_lrz.",
    )
    parser.add_argument("--climate-model", help="Sup3rCC model path, including version folder if needed.")
    parser.add_argument("--source-label", help="Compact label for Sup3rCC regridded filenames.")
    parser.add_argument("--grid-year", type=int, help="Override HSDS metadata year for regridding.")
    parser.add_argument("--hsds-profile", choices=("local", "private", "public"), default="local")
    parser.add_argument("--hsds-endpoint")
    parser.add_argument("--hsds-api-key")
    parser.add_argument("--hsds-username")
    parser.add_argument("--hsds-password")
    parser.add_argument("--hsds-bucket")
    parser.add_argument(
        "--local-config",
        type=Path,
        help="Optional local YAML passed through to regrid_eia860.py.",
    )
    parser.add_argument("--skip-merge", action="store_true")
    parser.add_argument("--skip-regrid", action="store_true")
    parser.add_argument("--skip-compare", action="store_true")
    return parser


def _add_repeated(command: list[str], flag: str, values: list[str] | None) -> None:
    for value in values or []:
        command.extend([flag, value])


def _add_optional(command: list[str], flag: str, value: object | None) -> None:
    if value is not None:
        command.extend([flag, str(value)])


def _parse_tokens(values: list[str] | None) -> list[str]:
    tokens: list[str] = []
    for value in values or []:
        for token in str(value).split(","):
            cleaned = token.strip()
            if cleaned:
                tokens.append(cleaned)
    return list(dict.fromkeys(tokens))


def _regrid_jobs(args: argparse.Namespace) -> list[RegridJob]:
    """Return concrete regridding jobs implied by the runner flags."""

    if (args.all_sources or args.all_sup3rcc) and (
        args.climate_model or args.source_label or args.grid_year
    ):
        raise SystemExit(
            "--all-sources/--all-sup3rcc cannot be combined with manual "
            "--climate-model, --source-label, or --grid-year."
        )

    sources = _parse_tokens(args.source)
    if args.all_sources:
        sources = list(dict.fromkeys([*sources, "wtk", "bchrrr", "nsrdb"]))
    unknown = sorted(set(sources).difference(DEFAULT_SOURCE_SPECS))
    if unknown:
        raise SystemExit(f"Unsupported source(s): {', '.join(unknown)}")

    jobs: list[RegridJob] = []
    # Standard resources have fixed grids, so they can be handled in one command.
    standard_sources = tuple(
        source for source in sources if DEFAULT_SOURCE_SPECS[source].hsds_source != "sup3rcc"
    )
    # Sup3rCC resources need an explicit model/version/year, so each model is its own job.
    manual_sup3rcc_sources = tuple(
        source for source in sources if DEFAULT_SOURCE_SPECS[source].hsds_source == "sup3rcc"
    )

    if standard_sources:
        jobs.append(RegridJob(sources=standard_sources))

    if args.all_sources or args.all_sup3rcc:
        sup3rcc_sources = manual_sup3rcc_sources or ("sup3rcc_wind", "sup3rcc_solar")
        for spec in SUP3RCC_MODEL_SPECS:
            jobs.append(
                RegridJob(
                    sources=sup3rcc_sources,
                    climate_model=spec.path,
                    source_label=spec.shortname,
                    grid_year=spec.first_year,
                )
            )
    elif manual_sup3rcc_sources:
        jobs.append(
            RegridJob(
                sources=manual_sup3rcc_sources,
                climate_model=args.climate_model,
                source_label=args.source_label,
                grid_year=args.grid_year,
            )
        )

    if not jobs:
        # Bare command default: rebuild the historical wind and solar mappings.
        jobs.append(RegridJob(sources=("bchrrr", "nsrdb")))
    return jobs


def _run(command: list[str]) -> None:
    script = Path(command[1]).name if len(command) > 1 else command[0]
    print(f"Running {script}", flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    python = sys.executable

    if not args.skip_merge:
        # Step 1: raw EIA-860 workbooks -> one filtered CSV per BA.
        command = [
            python,
            str(ROOT / "preprocessing" / "merge_eia860.py"),
            "--year",
            str(args.year),
            "--status",
            args.status,
            "--output-dir",
            str(args.filtered_dir),
        ]
        _add_optional(command, "--eia-root", args.eia_root)
        _add_repeated(command, "--ba", args.ba)
        _run(command)

    if not args.skip_regrid:
        for job in _regrid_jobs(args):
            # Step 2: filtered BA CSVs -> nearest HSDS resource gid CSVs.
            command = [
                python,
                str(ROOT / "preprocessing" / "regrid_eia860.py"),
                "--year",
                str(args.year),
                "--status",
                args.status,
                "--filtered-dir",
                str(args.filtered_dir),
                "--output-dir",
                str(args.staging_dir),
                "--fips-csv",
                str(args.fips_csv),
                "--hsds-profile",
                args.hsds_profile,
            ]
            _add_repeated(command, "--ba", args.ba)
            _add_repeated(command, "--source", list(job.sources))
            _add_optional(command, "--miso-lrz-shapefile", args.miso_lrz_shapefile)
            _add_optional(command, "--climate-model", job.climate_model)
            _add_optional(command, "--source-label", job.source_label)
            _add_optional(command, "--grid-year", job.grid_year)
            _add_optional(command, "--hsds-endpoint", args.hsds_endpoint)
            _add_optional(command, "--hsds-api-key", args.hsds_api_key)
            _add_optional(command, "--hsds-username", args.hsds_username)
            _add_optional(command, "--hsds-password", args.hsds_password)
            _add_optional(command, "--hsds-bucket", args.hsds_bucket)
            _add_optional(command, "--local-config", args.local_config)
            _run(command)
        print(
            f"Staged regridded files under {args.staging_dir}. "
            f"wxdata downloads read from {args.reference_dir}; compare and promote files before downloading.",
            flush=True,
        )

    if not args.skip_compare:
        # Step 3: compare regenerated files with the checked-in reference inputs.
        command = [
            python,
            str(ROOT / "preprocessing" / "compare_regridded.py"),
            "--staging-dir",
            str(args.staging_dir),
            "--reference-dir",
            str(args.reference_dir),
        ]
        _run(command)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
