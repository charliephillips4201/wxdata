"""List TAIESM SSP245 site-weather files that need repair.

This is intentionally narrow: it uses the current wxdata site-weather validation
against the current TAIESM EIA-860 regridded CSVs, then adds matching site-CF
files so they can be recomputed after the weather repair.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from wxdata.batch import load_config_set, planned_site_cf_for_set, planned_site_weather_downloads_for_set


CONFIGS = {
    "wind": Path("configs/ba/all_bas_2000_2099_taiesm1_wind.yaml"),
    "solar": Path("configs/ba/all_bas_2000_2099_taiesm1_solar.yaml"),
}
YEARS = set(range(2015, 2100))
SAFE_DELETE_MARKERS = (
    Path("site_weather/sup3rcc/conus_taiesm1_ssp245_r1i1p1f1/v0.2.2/eia860_2024_operable"),
    Path("site_cf/sup3rcc/conus_taiesm1_ssp245_r1i1p1f1/v0.2.2/eia860_2024_operable"),
)
WXDATA_ROOT = Path("C:/wxdata_local/wxdata")


def _rows_for_kind(kind: str) -> list[dict[str, str]]:
    config_set = load_config_set(CONFIGS[kind])
    weather_rows = planned_site_weather_downloads_for_set(
        config_set,
        years=YEARS,
        kinds={kind},
    )
    bad_weather = [
        row
        for row in weather_rows
        if row["action"] == "repair partial"
        and "conus_taiesm1_ssp245_r1i1p1f1" in str(row["output_h5"])
    ]
    bad_keys = {(str(row["region_code"]), int(row["year"]), str(row["kind"])) for row in bad_weather}

    cf_rows = planned_site_cf_for_set(config_set, years=YEARS, kinds={kind})
    matching_cf = [
        row
        for row in cf_rows
        if (str(row["region_code"]), int(row["year"]), str(row["kind"])) in bad_keys
        and Path(str(row["output_h5"])).exists()
    ]

    rows: list[dict[str, str]] = []
    for row in bad_weather:
        rows.append(
            {
                "product": "site_weather",
                "region_code": str(row["region_code"]),
                "year": str(row["year"]),
                "kind": str(row["kind"]),
                "path": str(row["output_h5"]),
                "action_reason": "site-weather H5 does not match current TAIESM regridded CSV",
                "rebuild_command": (
                    f"C:\\Users\\charl\\miniconda3\\envs\\wxdata\\python.exe -m wxdata.cli "
                    f"site-weather download --config {CONFIGS[kind]} --years {row['year']} "
                    f"--kind {kind} --hsds-profile public --execute"
                ),
            }
        )
    for row in matching_cf:
        rows.append(
            {
                "product": "site_cf",
                "region_code": str(row["region_code"]),
                "year": str(row["year"]),
                "kind": str(row["kind"]),
                "path": str(row["output_h5"]),
                "action_reason": "matching site-CF derived from bad site-weather file",
                "rebuild_command": (
                    f"C:\\Users\\charl\\miniconda3\\envs\\wxdata\\python.exe -m wxdata.cli "
                    f"rev-cf compute --config {CONFIGS[kind]} --years {row['year']} "
                    f"--kind {kind} --execute"
                ),
            }
        )
    return rows


def _validate_delete_path(path: Path) -> None:
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(WXDATA_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(f"Refusing to delete path outside {WXDATA_ROOT}: {path}") from exc
    if path.suffix.lower() != ".h5":
        raise ValueError(f"Refusing to delete non-H5 path: {path}")
    if not any(str(relative).startswith(str(marker)) for marker in SAFE_DELETE_MARKERS):
        raise ValueError(f"Refusing to delete path outside TAIESM SSP245 site folders: {path}")
    if path.exists() and not path.is_file():
        raise ValueError(f"Refusing to delete non-file path: {path}")


def _delete_rows(rows: list[dict[str, str]]) -> tuple[int, int]:
    deleted = 0
    already_missing = 0
    for row in rows:
        path = Path(row["path"])
        _validate_delete_path(path)
        if not path.exists():
            already_missing += 1
            continue
        path.unlink()
        deleted += 1
    return deleted, already_missing


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        default="reports/validation/taiesm_bad_site_files/delete_manifest.csv",
    )
    parser.add_argument("--delete", action="store_true", help="Delete the manifest rows after writing it.")
    parser.add_argument("--yes", action="store_true", help="Required with --delete.")
    args = parser.parse_args()

    rows = _rows_for_kind("wind") + _rows_for_kind("solar")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["product", "region_code", "year", "kind", "path", "action_reason", "rebuild_command"]
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {output}")
    print(f"rows={len(rows)}")
    by_product: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for row in rows:
        by_product[row["product"]] = by_product.get(row["product"], 0) + 1
        by_kind[f"{row['product']}:{row['kind']}"] = by_kind.get(f"{row['product']}:{row['kind']}", 0) + 1
    print(f"by_product={by_product}")
    print(f"by_kind={by_kind}")
    if args.delete:
        if not args.yes:
            raise ValueError("--delete requires --yes")
        deleted, already_missing = _delete_rows(rows)
        print(f"deleted={deleted}")
        print(f"already_missing={already_missing}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
