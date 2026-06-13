"""EIA-860 merge, regrid, and comparison helpers."""

from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from wxdata.artifacts import regridded_source_slug, safe_slug
from wxdata.resource_registry import resource_path


MERGE_KEYS = (
    "Utility ID",
    "Utility Name",
    "Plant Code",
    "Plant Name",
    "State",
    "County",
    "Sector",
    "Sector Name",
)
# EIA workbook columns kept after merging plant latitude/longitude onto generators.
BASE_COLUMNS = (
    "Plant Code",
    "Plant Name",
    "Technology",
    "Nameplate Capacity (MW)",
    "Nameplate Power Factor",
    "Summer Capacity (MW)",
    "Winter Capacity (MW)",
    "Utility ID",
    "Utility Name",
    "State",
    "County",
    "City",
    "Zip",
    "Street Address",
    "Latitude",
    "Longitude",
    "NERC Region",
    "Balancing Authority Code",
    "Balancing Authority Name",
    "Transmission or Distribution System Owner",
    "Transmission or Distribution System Owner ID",
    "Transmission or Distribution System Owner State",
    "Grid Voltage (kV)",
    "RTO/ISO LMP Node Designation",
    "Sector Name",
    "Generator ID",
)
STATUS_COLUMNS = (
    "Minimum Load (MW)",
    "Operating Month",
    "Operating Year",
    "Planned Retirement Month",
    "Planned Retirement Year",
)
TECHNOLOGIES = ("Onshore Wind Turbine", "Solar Photovoltaic")
LAT_COL = "Latitude"
LON_COL = "Longitude"
NAMEPLATE_COL = "Nameplate Capacity (MW)"
TECH_COL = "Technology"
MISO_LRZ_COL = "miso_lrz"


@dataclass(frozen=True)
class RegridSourceSpec:
    """One resource grid used for EIA-860 nearest-neighbor mapping."""

    source: str
    hsds_source: str
    grid_year: int | None
    technologies: tuple[str, ...]
    meta_fields: tuple[str, ...]
    climate_model: str | None = None

    @property
    def resource_path(self) -> str:
        if self.grid_year is None:
            raise ValueError(
                f"{self.source} requires an explicit grid_year because Sup3rCC "
                "metadata years vary by model/version."
            )
        return resource_path(self.hsds_source, self.grid_year, climate_model=self.climate_model)


# Wind resources map only wind generators; NSRDB maps only solar generators.
# Sup3rCC has separate wind/solar aliases so outputs can stay technology-specific.
DEFAULT_SOURCE_SPECS: dict[str, RegridSourceSpec] = {
    "bchrrr": RegridSourceSpec(
        source="bchrrr",
        hsds_source="bchrrr",
        grid_year=2019,
        technologies=("Onshore Wind Turbine",),
        meta_fields=(
            "latitude",
            "longitude",
            "elevation",
            "offshore",
            "country",
            "state",
            "county",
            "timezone",
        ),
    ),
    "wtk": RegridSourceSpec(
        source="wtk",
        hsds_source="wtk",
        grid_year=2014,
        technologies=("Onshore Wind Turbine",),
        meta_fields=(
            "latitude",
            "longitude",
            "elevation",
            "offshore",
            "country",
            "state",
            "county",
            "timezone",
        ),
    ),
    "nsrdb": RegridSourceSpec(
        source="nsrdb",
        hsds_source="nsrdb",
        grid_year=2019,
        technologies=("Solar Photovoltaic",),
        meta_fields=("latitude", "longitude", "elevation", "country", "state", "county", "timezone"),
    ),
    "sup3rcc": RegridSourceSpec(
        source="sup3rcc",
        hsds_source="sup3rcc",
        grid_year=None,
        technologies=TECHNOLOGIES,
        meta_fields=(
            "latitude",
            "longitude",
            "elevation",
            "offshore",
            "country",
            "state",
            "county",
            "timezone",
            "eez",
        ),
    ),
    "sup3rcc_wind": RegridSourceSpec(
        source="sup3rcc_wind",
        hsds_source="sup3rcc",
        grid_year=None,
        technologies=("Onshore Wind Turbine",),
        meta_fields=(
            "latitude",
            "longitude",
            "elevation",
            "offshore",
            "country",
            "state",
            "county",
            "timezone",
            "eez",
        ),
    ),
    "sup3rcc_solar": RegridSourceSpec(
        source="sup3rcc_solar",
        hsds_source="sup3rcc",
        grid_year=None,
        technologies=("Solar Photovoltaic",),
        meta_fields=(
            "latitude",
            "longitude",
            "elevation",
            "offshore",
            "country",
            "state",
            "county",
            "timezone",
            "eez",
        ),
    ),
}

FIELD_SUFFIXES = {
    "latitude": "lat",
    "longitude": "lon",
    "elevation": "elevation",
    "offshore": "offshore",
    "country": "country",
    "state": "state",
    "county": "county",
    "timezone": "timezone",
    "eez": "eez",
}


def status_slug(status: str) -> str:
    """Return the filename label for an EIA-860 generator status."""

    return safe_slug(str(status).strip().lower().replace(" and ", "_")).lower()


def default_eia_root(year: int) -> Path:
    return Path("inputs") / "eia860" / "raw" / str(year)


def filtered_filename(year: int, ba_code: str, status: str) -> str:
    return f"eia_860_{year}_{ba_code.upper()}_{status_slug(status)}.csv"


def regridded_filename(
    year: int,
    ba_code: str,
    source: str,
    status: str,
    *,
    climate_model: str | None = None,
    source_label: str | None = None,
) -> str:
    return f"{ba_code.upper()}_{regridded_source_slug(source, climate_model, source_label=source_label)}.csv"


def regridded_relative_path(
    year: int,
    ba_code: str,
    source: str,
    status: str,
    *,
    climate_model: str | None = None,
    source_label: str | None = None,
) -> Path:
    """Return the canonical folder-based EIA-860 regridded CSV path."""

    return Path(f"eia860_{year}_{status_slug(status)}") / regridded_filename(
        year,
        ba_code,
        source,
        status,
        climate_model=climate_model,
        source_label=source_label,
    )


def plant_workbook_path(eia_root: Path, year: int) -> Path:
    return eia_root / f"2___Plant_Y{year}.xlsx"


def generator_workbook_path(eia_root: Path, year: int) -> Path:
    return eia_root / f"3_1_Generator_Y{year}.xlsx"


def read_eia860_workbooks(eia_root: Path, year: int, status: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read raw EIA-860 plant and generator workbooks."""

    plant_path = plant_workbook_path(eia_root, year)
    generator_path = generator_workbook_path(eia_root, year)
    if not plant_path.exists():
        raise FileNotFoundError(f"Missing EIA-860 plant workbook: {plant_path}")
    if not generator_path.exists():
        raise FileNotFoundError(f"Missing EIA-860 generator workbook: {generator_path}")
    plants = pd.read_excel(plant_path, header=1)
    generators = pd.read_excel(generator_path, sheet_name=status, header=1)
    return plants, generators


def merge_plant_generator_frames(
    plants: pd.DataFrame,
    generators: pd.DataFrame,
    *,
    status: str,
) -> pd.DataFrame:
    """Merge EIA-860 plant lat/lon fields onto generator records."""

    merged = pd.merge(generators, plants, on=list(MERGE_KEYS), how="left")
    missing = [column for column in BASE_COLUMNS if column not in merged.columns]
    if missing:
        raise KeyError(f"Missing required EIA-860 columns: {', '.join(missing)}")
    selected_columns = list(BASE_COLUMNS)
    if status.lower() != "proposed":
        selected_columns.extend(column for column in STATUS_COLUMNS if column in merged.columns)
    out = merged[selected_columns].copy()
    out["Balancing Authority Code"] = out["Balancing Authority Code"].astype(str).str.strip().str.upper()
    return out[out[TECH_COL].isin(TECHNOLOGIES)].copy()


def ba_codes_from_merged(merged: pd.DataFrame) -> list[str]:
    return sorted(
        code
        for code in merged["Balancing Authority Code"].dropna().astype(str).str.strip().str.upper().unique()
        if code and code != "NAN"
    )


def write_filtered_ba_files(
    merged: pd.DataFrame,
    *,
    year: int,
    status: str,
    ba_codes: Iterable[str] | None,
    output_dir: Path,
) -> list[Path]:
    """Write one filtered wind/solar EIA-860 CSV per BA."""

    selected_bas = [code.upper() for code in ba_codes] if ba_codes else ba_codes_from_merged(merged)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for ba_code in selected_bas:
        subset = merged[merged["Balancing Authority Code"] == ba_code].copy()
        path = output_dir / filtered_filename(year, ba_code, status)
        subset.to_csv(path, index=False)
        written.append(path)
    return written


def normalize_county_name(name: object) -> str:
    if pd.isna(name):
        return ""
    value = str(name).lower().strip().replace("'", "").replace(".", "").replace("-", " ")
    value = " ".join(value.split())
    if value.startswith("saint "):
        value = "st " + value[len("saint ") :]
    for old, new in (
        ("la salle", "lasalle"),
        ("de kalb", "dekalb"),
        ("lake hurron", "lake huron"),
        ("de soto", "desoto"),
        ("de witt", "dewitt"),
    ):
        value = value.replace(old, new)
    for suffix in (" county", " borough", " parish", " municipality", " census area"):
        if value.endswith(suffix):
            return value[: -len(suffix)].strip()
    return value


def load_fips_lookup(fips_csv: Path) -> tuple[pd.DataFrame, dict[str, str]]:
    fips = pd.read_csv(fips_csv, dtype=str)
    fips["state_abbreviation"] = fips["state_abbreviation"].str.upper()
    fips["state_name_norm"] = fips["state_name"].str.lower().str.strip()
    fips["county_norm"] = fips["county_name"].apply(normalize_county_name)
    state_lookup = dict(
        fips[["state_name_norm", "state_abbreviation"]].drop_duplicates().itertuples(index=False, name=None)
    )
    return fips, state_lookup


def normalize_state(value: object, state_lookup: dict[str, str]) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if len(text) == 2 and text.isalpha():
        return text.upper()
    return state_lookup.get(text.lower(), text.upper())


def _with_gid(meta: pd.DataFrame, gids: Iterable[int] | None = None) -> pd.DataFrame:
    """Return metadata with a positional HSDS gid column."""

    meta = meta.copy()
    for column in ("gid", "index", "meta_index"):
        if column in meta.columns:
            meta = meta.drop(columns=column)
    values = np.asarray(list(gids), dtype=int) if gids is not None else np.arange(len(meta), dtype=int)
    if len(values) != len(meta):
        raise ValueError(f"Cannot assign {len(values)} gids to {len(meta)} metadata rows.")
    meta.insert(0, "gid", values)
    return meta


def load_resource_meta(resource_file: str, *, hsds_kwargs: dict[str, str] | None = None) -> pd.DataFrame:
    """Read all HSDS resource metadata with a stable gid column."""

    from rex import Resource

    with Resource(resource_file, hsds=True, hsds_kwargs=hsds_kwargs or {}) as resource:
        meta = resource.meta.reset_index()
    return _with_gid(meta)


def load_resource_coordinate_meta(
    resource_file: str,
    *,
    hsds_kwargs: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Read only latitude/longitude metadata needed for nearest-neighbor mapping."""

    from rex import Resource

    with Resource(resource_file, hsds=True, hsds_kwargs=hsds_kwargs or {}) as resource:
        coords = resource["meta", :, ["latitude", "longitude"]]
    frame = coords.reset_index() if hasattr(coords, "reset_index") else pd.DataFrame(coords)
    if list(frame.columns) == [0, 1]:
        frame.columns = ["latitude", "longitude"]
    frame = frame[["latitude", "longitude"]].copy()
    frame.insert(0, "gid", np.arange(len(frame), dtype=int))
    return frame


def load_resource_meta_rows(
    resource_file: str,
    gids: Iterable[int],
    *,
    hsds_kwargs: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Read full HSDS metadata only for selected resource gids."""

    from rex import ResourceX

    unique_gids = np.unique(np.asarray(list(gids), dtype=int))
    if unique_gids.size == 0:
        return pd.DataFrame()
    with ResourceX(resource_file, hsds=True, hsds_kwargs=hsds_kwargs or {}) as resource:
        rows = resource["meta", unique_gids].reset_index()
    return _with_gid(rows, unique_gids)


def _dataset_columns(source: str) -> dict[str, str]:
    columns = {
        "gid": f"{source}_gid",
        "nameplate": f"{source}_nameplate",
        "county_fips": f"{source}_county_FIPS_Code",
        "domain_flag": f"{source}_domain_flag",
    }
    for field, suffix in FIELD_SUFFIXES.items():
        columns[field] = f"{source}_{suffix}"
    return columns


def _output_columns(source: str, spec: RegridSourceSpec, *, include_lrz: bool) -> list[str]:
    columns = _dataset_columns(source)
    order = ["gid", "nameplate", *spec.meta_fields, "county_fips"]
    out = [columns[field] for field in order if field in columns]
    if include_lrz:
        out.append(MISO_LRZ_COL)
    return out


def _nearest_gids(points: pd.DataFrame, meta: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    from scipy.spatial import cKDTree

    coords = meta[["latitude", "longitude"]].astype(float).to_numpy()
    tree = cKDTree(coords)
    point_coords = points[[LAT_COL, LON_COL]].astype(float).to_numpy()
    _, positions = tree.query(point_coords, k=1)
    gids = meta["gid"].to_numpy(dtype=int)[positions]
    min_lat, max_lat = float(coords[:, 0].min()), float(coords[:, 0].max())
    min_lon, max_lon = float(coords[:, 1].min()), float(coords[:, 1].max())
    outside = (
        (point_coords[:, 0] < min_lat)
        | (point_coords[:, 0] > max_lat)
        | (point_coords[:, 1] < min_lon)
        | (point_coords[:, 1] > max_lon)
    )
    return gids, outside


def load_miso_lrz(path: Path | None):
    """Load a MISO LRZ shapefile, accepting either a .shp file or containing folder."""

    if path is None:
        return None
    import geopandas as gpd

    shapefile = Path(path)
    if shapefile.suffix.lower() != ".shp":
        matches = sorted(shapefile.glob("*.shp"))
        if len(matches) != 1:
            raise FileNotFoundError(f"Expected exactly one .shp in {shapefile}, found {len(matches)}")
        shapefile = matches[0]
    gdf = gpd.read_file(shapefile)
    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=4326)
    return gdf.to_crs("EPSG:4326")


def assign_miso_lrz(frame: pd.DataFrame, *, lat_col: str, lon_col: str, lrz_gdf) -> pd.Series:
    import geopandas as gpd

    zone_col = "Zone" if "Zone" in lrz_gdf.columns else "zone"
    points = gpd.GeoDataFrame(
        frame[[lat_col, lon_col]].copy(),
        geometry=gpd.points_from_xy(pd.to_numeric(frame[lon_col]), pd.to_numeric(frame[lat_col])),
        crs="EPSG:4326",
    )
    joined = gpd.sjoin(points, lrz_gdf[[zone_col, "geometry"]], how="left", predicate="intersects")
    if joined.index.duplicated().any():
        joined = joined[~joined.index.duplicated(keep="first")]
    return joined[zone_col].reindex(frame.index).fillna("")


def build_regridded_table(
    filtered: pd.DataFrame,
    *,
    ba_code: str,
    spec: RegridSourceSpec,
    meta: pd.DataFrame,
    fips_df: pd.DataFrame,
    state_lookup: dict[str, str],
    lrz_gdf=None,
    resource_file: str | None = None,
    hsds_kwargs: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Map one BA's EIA-860 generators to one HSDS resource grid."""

    # Only total MISO receives starter LRZ labels. The reviewed workbook under
    # inputs/miso_subregions is the runtime MISO subregion source.
    include_lrz = ba_code.upper() == "MISO"
    source = spec.source
    columns = _dataset_columns(source)
    output_columns = _output_columns(source, spec, include_lrz=include_lrz)
    subset = filtered[filtered[TECH_COL].astype(str).str.strip().isin(set(spec.technologies))].copy()
    subset[LAT_COL] = pd.to_numeric(subset[LAT_COL], errors="coerce")
    subset[LON_COL] = pd.to_numeric(subset[LON_COL], errors="coerce")
    subset[NAMEPLATE_COL] = pd.to_numeric(subset[NAMEPLATE_COL], errors="coerce").fillna(0.0)
    subset = subset.dropna(subset=[LAT_COL, LON_COL])
    subset = subset[subset[NAMEPLATE_COL] > 0].copy()
    if subset.empty:
        return pd.DataFrame(columns=output_columns)

    # Nearest-neighbor grid assignment happens on raw lat/lon coordinates.
    meta = meta.copy()
    meta["gid"] = pd.to_numeric(meta["gid"], errors="coerce")
    meta["latitude"] = pd.to_numeric(meta["latitude"], errors="coerce")
    meta["longitude"] = pd.to_numeric(meta["longitude"], errors="coerce")
    meta = meta.dropna(subset=["gid", "latitude", "longitude"]).copy()
    meta["gid"] = meta["gid"].astype(int)

    subset[columns["gid"]], outside = _nearest_gids(subset, meta)
    subset[columns["domain_flag"]] = outside.astype(int)
    grouped = (
        subset.groupby(columns["gid"], as_index=False)
        .agg(
            **{
                columns["nameplate"]: (NAMEPLATE_COL, "sum"),
                columns["domain_flag"]: (columns["domain_flag"], "max"),
            }
        )
        .sort_values(columns["gid"])
    )

    # After grouping plants by grid cell, read metadata only for the gids we kept.
    if resource_file:
        selected_meta = load_resource_meta_rows(
            resource_file,
            grouped[columns["gid"]].to_numpy(dtype=int),
            hsds_kwargs=hsds_kwargs,
        )
    else:
        selected_meta = meta[meta["gid"].isin(grouped[columns["gid"]])].copy()
    selected_meta = selected_meta.rename(columns={"gid": columns["gid"]})
    for field in spec.meta_fields:
        if field not in selected_meta.columns:
            selected_meta[field] = np.nan
    selected_meta["state_abbr"] = selected_meta["state"].apply(lambda value: normalize_state(value, state_lookup))
    selected_meta["county_norm"] = selected_meta["county"].apply(normalize_county_name)
    selected_meta = selected_meta.merge(
        fips_df[["state_abbreviation", "county_norm", "county_FIPS"]],
        left_on=["state_abbr", "county_norm"],
        right_on=["state_abbreviation", "county_norm"],
        how="left",
    )
    rename_map = {field: columns[field] for field in spec.meta_fields}
    rename_map["county_FIPS"] = columns["county_fips"]
    selected_meta = selected_meta.rename(columns=rename_map)
    out = grouped.merge(selected_meta, on=columns["gid"], how="left")
    if include_lrz:
        if lrz_gdf is None:
            raise ValueError("MISO regridding requires --miso-lrz-shapefile to write miso_lrz.")
        out[MISO_LRZ_COL] = assign_miso_lrz(
            out,
            lat_col=columns["latitude"],
            lon_col=columns["longitude"],
            lrz_gdf=lrz_gdf,
        )
    return out.reindex(columns=output_columns)


def regrid_filtered_file(
    filtered_csv: Path,
    *,
    year: int,
    ba_code: str,
    status: str,
    output_dir: Path,
    fips_csv: Path,
    sources: Iterable[str],
    hsds_kwargs: dict[str, str] | None = None,
    climate_model: str | None = None,
    source_label: str | None = None,
    grid_year: int | None = None,
    miso_lrz_shapefile: Path | None = None,
    meta_by_source: dict[str, pd.DataFrame] | None = None,
) -> list[Path]:
    """Write canonical regridded CSVs for one filtered EIA-860 BA file."""

    filtered = pd.read_csv(filtered_csv)
    fips_df, state_lookup = load_fips_lookup(fips_csv)
    lrz_gdf = load_miso_lrz(miso_lrz_shapefile) if ba_code.upper() == "MISO" else None
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for source in sources:
        base_spec = DEFAULT_SOURCE_SPECS[source]
        spec = (
            RegridSourceSpec(
                source=base_spec.source,
                hsds_source=base_spec.hsds_source,
                grid_year=grid_year or base_spec.grid_year,
                technologies=base_spec.technologies,
                meta_fields=base_spec.meta_fields,
                climate_model=climate_model,
            )
            if base_spec.hsds_source == "sup3rcc" or grid_year is not None
            else base_spec
        )
        meta = (
            meta_by_source[source].copy()
            if meta_by_source and source in meta_by_source
            else load_resource_meta(spec.resource_path, hsds_kwargs=hsds_kwargs)
        )
        table = build_regridded_table(
            filtered,
            ba_code=ba_code,
            spec=spec,
            meta=meta,
            fips_df=fips_df,
            state_lookup=state_lookup,
            lrz_gdf=lrz_gdf,
            resource_file=spec.resource_path,
            hsds_kwargs=hsds_kwargs,
        )
        path = output_dir / regridded_relative_path(
            year,
            ba_code,
            source,
            status,
            climate_model=climate_model,
            source_label=source_label,
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(path, index=False)
        written.append(path)
    return written


def parse_ba_list(values: Iterable[str] | None) -> list[str] | None:
    if not values:
        return None
    bas: list[str] = []
    for value in values:
        for token in str(value).split(","):
            code = token.strip().upper()
            if code:
                bas.append(code)
    return list(dict.fromkeys(bas))


def _first_gid_column(columns: Iterable[str]) -> str | None:
    return next((column for column in columns if column.endswith("_gid")), None)


def _sort_for_compare(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame.reset_index(drop=True)
    sort_frame = pd.DataFrame(index=frame.index)
    for column in frame.columns:
        series = frame[column]
        blank = series.isna() | series.astype(str).str.strip().eq("")
        numeric = pd.to_numeric(series, errors="coerce")
        if (numeric.notna() | blank).all():
            sort_frame[column] = numeric
        else:
            sort_frame[column] = series.fillna("").astype(str)
    order = sort_frame.sort_values(list(sort_frame.columns), kind="mergesort", na_position="first").index
    return frame.loc[order].reset_index(drop=True)


def compare_csv_pair(candidate: Path, reference: Path, *, numeric_tolerance: float = 1e-9) -> dict[str, object]:
    """Compare two generated regridded CSVs."""

    row: dict[str, object] = {
        "file": candidate.name,
        "candidate_path": str(candidate),
        "reference_path": str(reference),
        "reference_exists": reference.exists(),
        "columns_match": False,
        "shape_match": False,
        "data_match": False,
        "max_abs_numeric_diff": "",
        "detail": "",
    }
    if not reference.exists():
        row["detail"] = "missing reference"
        return row
    left = pd.read_csv(candidate, dtype=str)
    right = pd.read_csv(reference, dtype=str)
    left = _sort_for_compare(left)
    right = _sort_for_compare(right)
    row["columns_match"] = list(left.columns) == list(right.columns)
    row["shape_match"] = left.shape == right.shape
    if not row["columns_match"] or not row["shape_match"]:
        row["detail"] = f"candidate {left.shape} columns differ from reference {right.shape}"
        return row
    max_abs = 0.0
    for column in left.columns:
        left_series = left[column]
        right_series = right[column]
        if _numeric_compare_column(column, left_series, right_series):
            left_num = pd.to_numeric(left_series, errors="coerce")
            right_num = pd.to_numeric(right_series, errors="coerce")
            diff = (left_num - right_num).abs().max()
            if pd.notna(diff):
                max_abs = max(max_abs, float(diff))
        else:
            text_match = left_series.fillna("").astype(str).tolist() == right_series.fillna("").astype(str).tolist()
            if not text_match:
                row["detail"] = f"text differs in column {column}"
                row["max_abs_numeric_diff"] = max_abs
                return row
    row["max_abs_numeric_diff"] = max_abs
    row["data_match"] = max_abs <= numeric_tolerance
    if not row["data_match"]:
        row["detail"] = f"numeric difference exceeds tolerance {numeric_tolerance}"
    return row


def _numeric_compare_column(column: str, left: pd.Series, right: pd.Series) -> bool:
    text_tokens = ("fips", "county", "state", "country", "timezone", "eez", "lrz", "ba_code")
    if any(token in column.lower() for token in text_tokens):
        return False
    left_blank = left.isna() | left.astype(str).str.strip().eq("")
    right_blank = right.isna() | right.astype(str).str.strip().eq("")
    left_num = pd.to_numeric(left, errors="coerce")
    right_num = pd.to_numeric(right, errors="coerce")
    left_ok = left_num.notna() | left_blank
    right_ok = right_num.notna() | right_blank
    return bool(left_ok.all() and right_ok.all())


def compare_regridded_dirs(
    candidate_dir: Path,
    reference_dir: Path,
    *,
    pattern: str = "**/*.csv",
    numeric_tolerance: float = 1e-9,
) -> pd.DataFrame:
    rows = []
    for path in sorted(candidate_dir.glob(pattern)):
        relative = path.relative_to(candidate_dir)
        reference = reference_dir / relative
        row = compare_csv_pair(
            path,
            reference,
            numeric_tolerance=numeric_tolerance,
        )
        row["file"] = str(relative)
        rows.append(row)
    return pd.DataFrame(rows)


def hsds_kwargs_from_args(
    *,
    profile: str,
    endpoint: str | None,
    api_key: str | None,
    bucket: str | None,
    username: str | None = None,
    password: str | None = None,
) -> dict[str, str]:
    kwargs: dict[str, str] = {}
    if endpoint:
        kwargs["endpoint"] = endpoint
    elif profile == "public":
        kwargs["endpoint"] = "https://developer.nlr.gov/api/hsds"
    elif profile in {"local", "private"}:
        kwargs["endpoint"] = "http://localhost:5101"
    if api_key:
        kwargs["api_key"] = api_key
    if username:
        kwargs["username"] = username
    if password:
        kwargs["password"] = password
    if bucket:
        kwargs["bucket"] = bucket
    return kwargs


def infer_ba_from_filtered_path(path: Path, year: int, status: str) -> str:
    suffix = f"_{status_slug(status)}"
    pattern = rf"^eia_860_{year}_(?P<ba>.+?){re.escape(suffix)}\.csv$"
    match = re.match(pattern, path.name)
    if not match:
        raise ValueError(f"Could not infer BA code from {path.name}")
    return match.group("ba").upper()
