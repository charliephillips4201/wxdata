"""Map filtered EIA-860 BA generator CSVs to HSDS resource gids."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.eia860 import (  # noqa: E402
    DEFAULT_SOURCE_SPECS,
    RegridSourceSpec,
    filtered_filename,
    hsds_kwargs_from_args,
    infer_ba_from_filtered_path,
    load_resource_coordinate_meta,
    parse_ba_list,
    regrid_filtered_file,
    status_slug,
)


def _parse_tokens(values: list[str] | None, *, default: list[str] | None = None) -> list[str]:
    if not values:
        return list(default or [])
    tokens: list[str] = []
    for value in values:
        for token in str(value).split(","):
            cleaned = token.strip()
            if cleaned:
                tokens.append(cleaned)
    return list(dict.fromkeys(tokens))


def _local_hsds_settings(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            data = yaml.safe_load(handle) or {}
    except yaml.YAMLError as exc:
        raise SystemExit(f"Could not parse local HSDS config {path}: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _hsds_arg(value: str | None, *fallbacks: object) -> str | None:
    if value:
        return value
    for fallback in fallbacks:
        if fallback not in (None, ""):
            return str(fallback)
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create canonical EIA-860 regridded point CSVs for BA renewable sites.",
    )
    parser.add_argument("--year", type=int, required=True, help="EIA-860 year, for example 2022.")
    parser.add_argument("--status", default="Operable", help="Generator status. Default: Operable.")
    parser.add_argument(
        "--filtered-dir",
        type=Path,
        default=Path("inputs/eia860/filtered"),
        help="Folder containing filtered BA CSVs from merge_eia860.py.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("inputs/regridded_points"),
        help="Folder for regridded output CSVs. Default: inputs/regridded_points.",
    )
    parser.add_argument(
        "--fips-csv",
        type=Path,
        default=Path("inputs/fips/state_and_county_fips_codes.csv"),
        help="State/county FIPS lookup CSV.",
    )
    parser.add_argument(
        "--ba",
        action="append",
        help="BA code to regrid. Repeat this flag or pass a comma list. Omit for all filtered files.",
    )
    parser.add_argument(
        "--source",
        action="append",
        help=(
            "Resource source to regrid to. Repeat or comma-separate. "
            "Default: bchrrr,nsrdb."
        ),
    )
    parser.add_argument(
        "--climate-model",
        help="Sup3rCC model path, including version folder if needed, for sup3rcc sources.",
    )
    parser.add_argument(
        "--source-label",
        help="Optional compact label to include in Sup3rCC regridded filenames.",
    )
    parser.add_argument(
        "--grid-year",
        type=int,
        help="Override the HSDS metadata year used for nearest-neighbor mapping.",
    )
    parser.add_argument(
        "--miso-lrz-shapefile",
        type=Path,
        default=Path("inputs/shapefiles/miso_lrz"),
        help="MISO LRZ .shp file or folder containing exactly one .shp file.",
    )
    parser.add_argument(
        "--hsds-profile",
        choices=("local", "private", "public"),
        default="local",
        help="HSDS profile. Default: local.",
    )
    parser.add_argument("--hsds-endpoint", help="Override HSDS endpoint URL.")
    parser.add_argument("--hsds-api-key", help="HSDS API key, mainly for public HSDS.")
    parser.add_argument("--hsds-username", help="Private/local HSDS username, if needed.")
    parser.add_argument("--hsds-password", help="Private/local HSDS password, if needed.")
    parser.add_argument("--hsds-bucket", help="Private/local HSDS bucket, if needed.")
    parser.add_argument(
        "--local-config",
        type=Path,
        default=Path("configs/local.yaml"),
        help="Optional local YAML with api_keys.hsds and hsds settings.",
    )
    return parser


def _filtered_paths(args: argparse.Namespace) -> list[tuple[str, Path]]:
    ba_codes = parse_ba_list(args.ba)
    if ba_codes:
        return [
            (ba_code, args.filtered_dir / filtered_filename(args.year, ba_code, args.status))
            for ba_code in ba_codes
        ]

    # If --ba is omitted, process every filtered BA file already present.
    pattern = f"eia_860_{args.year}_*_{status_slug(args.status)}.csv"
    return [
        (infer_ba_from_filtered_path(path, args.year, args.status), path)
        for path in sorted(args.filtered_dir.glob(pattern))
    ]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sources = _parse_tokens(args.source, default=["bchrrr", "nsrdb"])
    unknown = sorted(set(sources).difference(DEFAULT_SOURCE_SPECS))
    if unknown:
        raise SystemExit(f"Unsupported source(s): {', '.join(unknown)}")

    paths = _filtered_paths(args)
    if not paths:
        raise SystemExit(f"No filtered EIA-860 CSVs found in {args.filtered_dir}")
    missing = [str(path) for _ba_code, path in paths if not path.exists()]
    if missing:
        raise SystemExit("Missing filtered EIA-860 CSV(s):\n" + "\n".join(missing))
    if any(ba_code == "MISO" for ba_code, _path in paths) and not args.miso_lrz_shapefile:
        raise SystemExit("MISO regridding needs --miso-lrz-shapefile so miso_lrz can be written.")

    # configs/local.yaml is ignored by Git and supplies machine-specific HSDS settings.
    local_settings = _local_hsds_settings(args.local_config)
    local_api_keys = local_settings.get("api_keys", {})
    local_api_keys = local_api_keys if isinstance(local_api_keys, dict) else {}
    local_hsds = local_settings.get("hsds", {})
    local_hsds = local_hsds if isinstance(local_hsds, dict) else {}
    profile = str(args.hsds_profile or local_hsds.get("profile") or "local").lower()
    profile = "private" if profile == "local" else profile
    profile_settings = local_hsds.get(profile, {})
    profile_settings = profile_settings if isinstance(profile_settings, dict) else {}
    if profile == "public":
        api_key = _hsds_arg(args.hsds_api_key, local_api_keys.get("hsds"), profile_settings.get("api_key"))
    else:
        api_key = _hsds_arg(args.hsds_api_key, profile_settings.get("api_key"))

    hsds_kwargs = hsds_kwargs_from_args(
        profile=profile,
        endpoint=_hsds_arg(args.hsds_endpoint, profile_settings.get("endpoint")),
        api_key=api_key,
        username=_hsds_arg(args.hsds_username, profile_settings.get("username")),
        password=_hsds_arg(args.hsds_password, profile_settings.get("password")),
        bucket=_hsds_arg(args.hsds_bucket, profile_settings.get("bucket"), local_hsds.get("bucket")),
    )
    meta_by_source = {}
    meta_by_resource: dict[str, object] = {}
    for source in sources:
        base_spec = DEFAULT_SOURCE_SPECS[source]
        # Sup3rCC model/version folders cover different years, so the user must pick the grid year.
        if base_spec.hsds_source == "sup3rcc" and args.grid_year is None:
            raise SystemExit(
                f"{source} requires --grid-year because Sup3rCC metadata years vary "
                "by model/version."
            )
        spec = (
            RegridSourceSpec(
                source=base_spec.source,
                hsds_source=base_spec.hsds_source,
                grid_year=args.grid_year or base_spec.grid_year,
                technologies=base_spec.technologies,
                meta_fields=base_spec.meta_fields,
                climate_model=args.climate_model,
            )
            if base_spec.hsds_source == "sup3rcc" or args.grid_year is not None
            else base_spec
        )
        resource_file = spec.resource_path
        if resource_file not in meta_by_resource:
            print(f"Reading {source} coordinate metadata: {resource_file}")
            meta_by_resource[resource_file] = load_resource_coordinate_meta(
                resource_file,
                hsds_kwargs=hsds_kwargs,
            )
        else:
            # Wind and solar Sup3rCC mappings often use the same HSDS file.
            print(f"Reusing {source} coordinate metadata: {resource_file}")
        meta_by_source[source] = meta_by_resource[resource_file]

    written: list[Path] = []
    for ba_code, filtered_csv in paths:
        print(f"Regridding {ba_code} from {filtered_csv}")
        written.extend(
            regrid_filtered_file(
                filtered_csv,
                year=args.year,
                ba_code=ba_code,
                status=args.status,
                output_dir=args.output_dir,
                fips_csv=args.fips_csv,
                sources=sources,
                hsds_kwargs=hsds_kwargs,
                climate_model=args.climate_model,
                source_label=args.source_label,
                grid_year=args.grid_year,
                miso_lrz_shapefile=args.miso_lrz_shapefile,
                meta_by_source=meta_by_source,
            )
        )

    for path in written:
        print(path)
    print(f"Wrote {len(written)} regridded EIA-860 CSV(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
