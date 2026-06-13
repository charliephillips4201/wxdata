"""Build the reviewed MISO renewable subregion workbook.

The shapefile overlay creates the first-pass labels. The workbook is the file
normal wxdata commands read, so any manually filled labels in it are respected.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.miso import ba_code_for_miso_lrz, normalize_miso_lrz, read_miso_site_map  # noqa: E402


SOURCE_RE = re.compile(r"^MISO_(?!\d{4}_)(?P<source_key>.+)\.csv$", re.IGNORECASE)
MAPPING_COLUMNS = (
    "generator_set",
    "source_key",
    "gid",
    "lat",
    "lon",
    "miso_lrz",
    "miso_subregion",
    "assignment_method",
    "notes",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create the MISO gid-to-subregion workbook from the MISO Market shapefile.",
    )
    parser.add_argument("--generator-set", default="eia860_2024_operable")
    parser.add_argument(
        "--regridded-dir",
        type=Path,
        default=Path("inputs/regridded_points"),
        help="Folder containing generator-set subfolders.",
    )
    parser.add_argument(
        "--shapefile",
        type=Path,
        default=Path("inputs/shapefiles/miso_lrz/MISO Market.shp"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("inputs/miso_subregions/eia860_2024_operable_miso_subregions.xlsx"),
    )
    parser.add_argument(
        "--compare-csv",
        type=Path,
        default=Path("inputs/miso_lrz/miso_renewable_gid_map.csv"),
    )
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=Path("reports/validation/miso_subregions"),
    )
    return parser


def _resolve_shapefile(path: Path) -> Path:
    if path.is_dir():
        matches = sorted(path.glob("*.shp"))
        if not matches:
            raise FileNotFoundError(f"No .shp file found under {path}")
        return matches[0]
    return path


def _pick_column(frame: pd.DataFrame, suffix: str, fallback: tuple[str, ...]) -> str:
    lower = {column.lower(): column for column in frame.columns}
    for name in fallback:
        if name.lower() in lower:
            return lower[name.lower()]
    matches = [column for column in frame.columns if column.lower().endswith(suffix)]
    if not matches:
        raise ValueError(f"Could not find a column ending with {suffix!r}.")
    return matches[0]


def _miso_regridded_files(generator_dir: Path) -> list[Path]:
    files = []
    for path in sorted(generator_dir.glob("MISO_*.csv")):
        if SOURCE_RE.match(path.name):
            files.append(path)
    return files


def _overlay_lrz(frame: pd.DataFrame, *, lat_col: str, lon_col: str, shapefile: Path) -> pd.Series:
    import geopandas as gpd

    zones = gpd.read_file(shapefile)
    if "Zone" not in zones.columns:
        raise ValueError(f"{shapefile} must contain a Zone column.")
    zones = zones.loc[:, ["Zone", "geometry"]].copy()
    points = gpd.GeoDataFrame(
        {"_row_id": range(len(frame))},
        geometry=gpd.points_from_xy(
            pd.to_numeric(frame[lon_col], errors="coerce"),
            pd.to_numeric(frame[lat_col], errors="coerce"),
        ),
        crs="EPSG:4326",
    )
    if zones.crs:
        points = points.to_crs(zones.crs)
    joined = gpd.sjoin(points, zones, how="left", predicate="within")
    labels = pd.Series("", index=frame.index, dtype="object")
    for row_id, group in joined.groupby("_row_id"):
        zones_for_point = sorted(
            {
                normalize_miso_lrz(value)
                for value in group["Zone"].dropna().astype(str)
                if normalize_miso_lrz(value)
            }
        )
        if len(zones_for_point) == 1:
            labels.iloc[int(row_id)] = zones_for_point[0]
    return labels


def _mapping_rows(path: Path, *, generator_set: str, shapefile: Path) -> pd.DataFrame:
    match = SOURCE_RE.match(path.name)
    if not match:
        raise ValueError(f"Not a total MISO regridded file: {path}")
    source_key = match.group("source_key")
    frame = pd.read_csv(path)
    gid_col = _pick_column(frame, "_gid", ("gid", "resource_gid", "hsds_gid", "sc_point_gid"))
    lat_col = _pick_column(frame, "_lat", ("lat", "latitude"))
    lon_col = _pick_column(frame, "_lon", ("lon", "longitude"))
    lrz = _overlay_lrz(frame, lat_col=lat_col, lon_col=lon_col, shapefile=shapefile)
    out = pd.DataFrame(
        {
            "generator_set": generator_set,
            "source_key": source_key,
            "gid": pd.to_numeric(frame[gid_col], errors="coerce").astype("Int64"),
            "lat": pd.to_numeric(frame[lat_col], errors="coerce"),
            "lon": pd.to_numeric(frame[lon_col], errors="coerce"),
            "miso_lrz": lrz,
            "miso_subregion": lrz.map(ba_code_for_miso_lrz),
            "assignment_method": lrz.where(lrz.eq(""), "shapefile_overlay"),
            "notes": "",
        }
    )
    out["assignment_method"] = out["assignment_method"].replace("", "unassigned")
    return out.loc[:, MAPPING_COLUMNS].dropna(subset=["gid"]).copy()


def _comparison(new_map: pd.DataFrame, old_csv: Path) -> pd.DataFrame:
    if not old_csv.exists():
        return pd.DataFrame(columns=["status"])
    old = read_miso_site_map(old_csv)
    old = old.rename(
        columns={
            "miso_lrz": "old_miso_lrz",
            "ba_code": "old_miso_subregion",
        }
    )
    keep = ["generator_set", "source_key", "gid", "old_miso_lrz", "old_miso_subregion"]
    old = old.loc[:, [column for column in keep if column in old.columns]].copy()
    merged = new_map.merge(old, on=["generator_set", "source_key", "gid"], how="outer", indicator=True)
    merged["status"] = "match"
    merged.loc[merged["_merge"].eq("left_only"), "status"] = "missing_old_reference"
    merged.loc[merged["_merge"].eq("right_only"), "status"] = "missing_new_mapping"
    both = merged["_merge"].eq("both")
    changed = both & (
        merged["miso_lrz"].fillna("").ne(merged["old_miso_lrz"].fillna(""))
        | merged["miso_subregion"].fillna("").ne(merged["old_miso_subregion"].fillna(""))
    )
    merged.loc[changed, "status"] = "changed"
    return merged.drop(columns=["_merge"])


def _apply_existing_manual_overrides(mapping: pd.DataFrame, output: Path) -> pd.DataFrame:
    """Keep hand-filled workbook labels if the builder is run again."""

    if not output.exists():
        return mapping
    existing = read_miso_site_map(output)
    if existing.empty:
        return mapping
    keep = [
        "generator_set",
        "source_key",
        "gid",
        "miso_lrz",
        "miso_subregion",
        "assignment_method",
        "notes",
    ]
    existing = existing.loc[:, [column for column in keep if column in existing.columns]].copy()
    existing = existing.rename(
        columns={
            "miso_lrz": "old_miso_lrz",
            "miso_subregion": "old_miso_subregion",
            "assignment_method": "old_assignment_method",
            "notes": "old_notes",
        }
    )
    merged = mapping.merge(existing, on=["generator_set", "source_key", "gid"], how="left")
    old_lrz = merged["old_miso_lrz"].fillna("").astype(str).str.strip()
    old_subregion = merged["old_miso_subregion"].fillna("").astype(str).str.strip()
    old_method = merged["old_assignment_method"].fillna("").astype(str).str.strip().str.lower()
    has_old_label = old_lrz.ne("") | old_subregion.ne("")
    should_keep = old_method.eq("manual_override") | (
        merged["assignment_method"].eq("unassigned") & has_old_label
    )
    merged.loc[should_keep, "miso_lrz"] = old_lrz[should_keep]
    merged.loc[should_keep, "miso_subregion"] = old_subregion[should_keep]
    merged.loc[should_keep, "assignment_method"] = "manual_override"
    if "old_notes" in merged.columns:
        merged.loc[should_keep, "notes"] = merged.loc[should_keep, "old_notes"].fillna("")
    return merged.loc[:, MAPPING_COLUMNS].copy()


def _write_validation_reports(
    *,
    mapping: pd.DataFrame,
    summary: pd.DataFrame,
    comparison: pd.DataFrame,
    report_dir: Path,
) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    mapping.to_csv(report_dir / "miso_subregion_mapping.csv", index=False)
    summary.to_csv(report_dir / "miso_subregion_summary.csv", index=False)
    mapping[mapping["assignment_method"].eq("unassigned")].to_csv(
        report_dir / "miso_subregion_unassigned.csv",
        index=False,
    )
    mapping[mapping["assignment_method"].eq("manual_override")].to_csv(
        report_dir / "miso_subregion_manual_rows.csv",
        index=False,
    )
    if comparison.empty:
        return
    comparison.to_csv(report_dir / "miso_subregion_old_csv_comparison.csv", index=False)
    comparison.groupby(["source_key", "status"], dropna=False).size().rename("rows").reset_index().to_csv(
        report_dir / "miso_subregion_comparison_summary.csv",
        index=False,
    )
    comparison[comparison["status"].eq("changed")].to_csv(
        report_dir / "miso_subregion_changed_assignments.csv",
        index=False,
    )
    comparison[comparison["status"].isin(["missing_old_reference", "missing_new_mapping"])].to_csv(
        report_dir / "miso_subregion_missing_extra_gids.csv",
        index=False,
    )


def write_workbook_and_reports(
    *,
    generator_set: str,
    regridded_dir: Path,
    shapefile: Path,
    output: Path,
    compare_csv: Path,
    report_dir: Path,
) -> Path:
    generator_dir = regridded_dir / generator_set
    files = _miso_regridded_files(generator_dir)
    if not files:
        raise FileNotFoundError(f"No total MISO regridded CSVs found under {generator_dir}")
    shapefile = _resolve_shapefile(shapefile)
    mapping = pd.concat(
        [_mapping_rows(path, generator_set=generator_set, shapefile=shapefile) for path in files],
        ignore_index=True,
    )
    mapping = _apply_existing_manual_overrides(mapping, output)
    comparison = _comparison(mapping, compare_csv)
    summary = (
        mapping.groupby(["source_key", "assignment_method"], dropna=False)
        .size()
        .rename("rows")
        .reset_index()
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output) as writer:
        mapping.to_excel(writer, sheet_name="mapping", index=False)
        summary.to_excel(writer, sheet_name="summary", index=False)
        mapping[mapping["assignment_method"].eq("unassigned")].to_excel(
            writer,
            sheet_name="unassigned",
            index=False,
        )
        if not comparison.empty:
            comparison.to_excel(writer, sheet_name="old_csv_comparison", index=False)

    _write_validation_reports(
        mapping=mapping,
        summary=summary,
        comparison=comparison,
        report_dir=report_dir,
    )
    return output


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    output = write_workbook_and_reports(
        generator_set=args.generator_set,
        regridded_dir=args.regridded_dir,
        shapefile=args.shapefile,
        output=args.output,
        compare_csv=args.compare_csv,
        report_dir=args.report_dir,
    )
    print(f"Wrote MISO subregion workbook to {output}")
    print(f"Wrote validation reports to {args.report_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
