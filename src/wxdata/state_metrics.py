"""Build state-level load, renewable CF, scenario metrics, and pools."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time

import h5py
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from wxdata.artifacts import safe_slug
from wxdata.config import ConfigError, infer_repo_root, load_config_file, normalize_inputs_root, parse_bool, resolve_path
from wxdata.net_load import (
    NetLoadConfig,
    _read_load_csv,
    _scenario_specs,
    installed_scenario_name,
    load_csv_path,
    load_net_load_config,
    renewable_model_case,
    regridded_capacity_path,
    site_cf_h5_path,
    source_window_for_year,
)


STATE_ABBREVIATIONS = {
    "Alabama": "AL",
    "Alaska": "AK",
    "Arizona": "AZ",
    "Arkansas": "AR",
    "California": "CA",
    "Colorado": "CO",
    "Connecticut": "CT",
    "Delaware": "DE",
    "District of Columbia": "DC",
    "Florida": "FL",
    "Georgia": "GA",
    "Hawaii": "HI",
    "Idaho": "ID",
    "Illinois": "IL",
    "Indiana": "IN",
    "Iowa": "IA",
    "Kansas": "KS",
    "Kentucky": "KY",
    "Louisiana": "LA",
    "Maine": "ME",
    "Maryland": "MD",
    "Massachusetts": "MA",
    "Michigan": "MI",
    "Minnesota": "MN",
    "Mississippi": "MS",
    "Missouri": "MO",
    "Montana": "MT",
    "Nebraska": "NE",
    "Nevada": "NV",
    "New Hampshire": "NH",
    "New Jersey": "NJ",
    "New Mexico": "NM",
    "New York": "NY",
    "North Carolina": "NC",
    "North Dakota": "ND",
    "Ohio": "OH",
    "Oklahoma": "OK",
    "Oregon": "OR",
    "Pennsylvania": "PA",
    "Rhode Island": "RI",
    "South Carolina": "SC",
    "South Dakota": "SD",
    "Tennessee": "TN",
    "Texas": "TX",
    "Utah": "UT",
    "Vermont": "VT",
    "Virginia": "VA",
    "Washington": "WA",
    "West Virginia": "WV",
    "Wisconsin": "WI",
    "Wyoming": "WY",
}
ABBREVIATION_TO_STATE = {abbr: name for name, abbr in STATE_ABBREVIATIONS.items()}
MISO_TOTAL_CODES = {"MISO", "MISO_SUBREGION_SUM"}
STATE_BUILD_MANIFEST_COLUMNS = (
    "state_abbr",
    "state_name",
    "status",
    "skip_or_failure_reason",
    "modeled_load_bas",
    "excluded_load_bas",
    "missing_required_load_bas",
    "population_weighting_method",
    "state_load_coverage_note",
    "output_path",
    "load_path",
    "wind_cf_path",
    "solar_cf_path",
    "wind_installed_mw",
    "solar_installed_mw",
    "state_type",
    "scenarios_written",
    "rows_written",
    "elapsed_seconds",
)
STATE_METADATA_COLUMNS = (
    "state_abbr",
    "state_name",
    "metric",
    "scenario",
    "source_path",
    "wind_capacity_mw",
    "solar_capacity_mw",
    "total_capacity_mw",
    "installed_wind_capacity_mw",
    "installed_solar_capacity_mw",
    "installed_total_capacity_mw",
    "state_type",
    "has_load",
    "has_wind",
    "has_solar",
    "has_renewable",
    "peak_load_mw",
    "average_load_mw",
)
STATE_SCALING_COLUMNS = (
    "state_abbr",
    "state_name",
    "year",
    "load_case",
    "population_source",
    "population_year",
    "population_weighting_method",
    "gcam_scenario",
    "gcam_target_year",
    "raw_state_annual_load_twh",
    "gcam_state_annual_load_twh",
    "state_scaling_factor",
)
STATE_POOL_MEMBERS_COLUMNS = (
    "state_abbr",
    "state_name",
    "load_case",
    "state_type",
    "has_load",
    "has_wind",
    "has_solar",
    "has_net_load",
    "pool_eligible",
    "exclusion_reason",
)


@dataclass(frozen=True)
class StateMetricsConfig:
    """Normalized state-level metric build config."""

    config_path: Path
    repo_root: Path
    inputs_root: Path
    local_data_root: Path
    paper_data_root: Path
    net_load_config: NetLoadConfig
    county_mapping_path: Path
    population_path: Path
    population_year: int
    population_weighting_method: str
    excluded_load_bas: tuple[str, ...]
    gcam_data_dir: Path
    states: tuple[str, ...]
    include_dc: bool
    build_pool: bool
    pool_region_code: str
    pool_load_cases: tuple[str, ...]
    strict_all_50_plus_dc: bool
    dry_run: bool

    @property
    def source_bundle(self) -> str:
        return self.net_load_config.source_bundle

    @property
    def start_year(self) -> int:
        return self.net_load_config.start_year

    @property
    def end_year(self) -> int:
        return self.net_load_config.end_year

    @property
    def years(self) -> tuple[int, ...]:
        return self.net_load_config.years

    @property
    def generator_set(self) -> str:
        return self.net_load_config.generator_set

    @property
    def period_label(self) -> str:
        return f"{self.start_year}_{self.end_year}"

    @property
    def model_case(self) -> str:
        return renewable_model_case(self.net_load_config)


def load_state_metrics_config(path: str | Path) -> StateMetricsConfig:
    """Load and normalize a state-level metric build config."""

    config_path = Path(path).resolve()
    raw = load_config_file(config_path)
    base_dir = config_path.parent
    repo_root = infer_repo_root(base_dir)
    inputs_root = normalize_inputs_root(raw, base_dir, repo_root)
    net_path = resolve_path(str(raw.get("net_load_config", "")), base_dir, repo_root=repo_root, inputs_root=inputs_root)
    if net_path is None:
        raise ConfigError("state metrics config requires net_load_config.")
    net_config = load_net_load_config(net_path)
    local_data_root = Path(raw.get("local_data_root") or net_config.local_data_root)
    paper_data_root = _resolve_state_path(raw.get("paper_data_root"), base_dir, repo_root=repo_root, default=repo_root / "paper_data")
    county_mapping = _resolve_state_path(
        raw.get("county_mapping"),
        base_dir,
        repo_root=repo_root,
        default=inputs_root / "county_mapping" / "ba_service_territory_2019.csv",
    )
    population = _resolve_state_path(
        raw.get("population"),
        base_dir,
        repo_root=repo_root,
        default=inputs_root / "population" / "county_populations_2000_to_2020.csv",
    )
    gcam_dir = _resolve_state_path(
        raw.get("gcam_data_dir"),
        base_dir,
        repo_root=repo_root,
        default=paper_data_root / "data" / "source_inputs" / "gcam_usa",
    )
    states_settings = raw.get("states", {})
    states_settings = states_settings if isinstance(states_settings, dict) else {}
    include_dc = parse_bool(states_settings.get("include_dc"), default=True)
    states = _parse_state_selection(states_settings.get("include", ["ALL"]), states_settings.get("exclude", []), include_dc=include_dc)
    pool = raw.get("pool", {})
    pool = pool if isinstance(pool, dict) else {}
    state_load = raw.get("state_load", {})
    state_load = state_load if isinstance(state_load, dict) else {}
    return StateMetricsConfig(
        config_path=config_path,
        repo_root=repo_root,
        inputs_root=inputs_root,
        local_data_root=local_data_root,
        paper_data_root=paper_data_root,
        net_load_config=net_config,
        county_mapping_path=county_mapping,
        population_path=population,
        population_year=int(state_load.get("population_year", 2020)),
        population_weighting_method=str(state_load.get("population_weighting_method") or "static_pop_2020_tell_shaped"),
        excluded_load_bas=_parse_ba_codes(state_load.get("excluded_load_bas", [])),
        gcam_data_dir=gcam_dir,
        states=states,
        include_dc=include_dc,
        build_pool=parse_bool(pool.get("include"), default=True),
        pool_region_code=safe_slug(str(pool.get("region_code") or "US_STATES")).upper(),
        pool_load_cases=_parse_load_cases(pool.get("load_cases", ["ALL"])),
        strict_all_50_plus_dc=parse_bool(pool.get("strict_all_50_plus_dc"), default=False),
        dry_run=parse_bool(raw.get("dry_run"), default=net_config.dry_run),
    )


STATE_PARQUET_COMPRESSION = "zstd"


def planned_state_metric_builds(config: StateMetricsConfig, *, years: set[int] | None = None) -> list[dict[str, object]]:
    """Return a dry-run plan for state-level metric builds."""

    selected = _selected_years(config, years)
    states = _selected_states(config)
    gcam_files = [str(path) for path in sorted(config.gcam_data_dir.glob("electricity_demand_*.csv"))]
    rows = []
    for state in states:
        rows.append(
            {
                "label": f"{state} state scenario metrics {selected[0]}-{selected[-1]}",
                "region_code": state,
                "state_abbr": state,
                "start_year": selected[0],
                "end_year": selected[-1],
                "status": "planned",
                "action": "overwrite" if state_scenario_metrics_path(config, state, selected).exists() else "create",
                "reads": [
                    str(config.county_mapping_path),
                    str(config.population_path),
                    *gcam_files,
                    str(config.net_load_config.config_path),
                ],
                "writes": str(state_scenario_metrics_path(config, state, selected)),
                "output_parquet": str(state_scenario_metrics_path(config, state, selected)),
                "file_format": "parquet",
                "build_manifest": str(state_build_manifest_path(config, selected)),
                "expected_columns": "time_utc, scenario, wind/solar ingredients, load_mw__*, net_load_mw__*",
            }
        )
    return rows


def state_metrics_manifest_path(config: StateMetricsConfig, *, years: set[int] | None = None) -> Path:
    """Return the state-metrics build manifest path."""

    return state_build_manifest_path(config, _selected_years(config, years))


def build_state_metric_outputs(config: StateMetricsConfig, *, years: set[int] | None = None) -> Path:
    """Build state-level product Parquet files and CSV state manifests."""

    selected = _selected_years(config, years)
    states = _selected_states(config)
    weights = state_county_weights(
        config.county_mapping_path,
        config.population_path,
        miso_subregions=config.net_load_config.miso_subregions,
        include_dc=config.include_dc,
        population_year=config.population_year,
        excluded_load_bas=config.excluded_load_bas,
    )
    weights = weights[weights["state_abbr"].isin(states)].copy()
    all_weights = state_county_weights(
        config.county_mapping_path,
        config.population_path,
        miso_subregions=config.net_load_config.miso_subregions,
        include_dc=config.include_dc,
        population_year=config.population_year,
    )
    all_weights = all_weights[all_weights["state_abbr"].isin(states)].copy()
    coverage = _state_load_coverage(all_weights, weights, excluded_load_bas=config.excluded_load_bas)
    gcam_targets = read_gcam_state_targets(config.gcam_data_dir, states=states, years=selected)
    load_frames, load_missing, scaling_rows = build_state_load_frames(config, weights, gcam_targets, selected)
    wind_frames, wind_capacity, wind_missing = build_state_cf_frames(config, states, selected, kind="wind")
    solar_frames, solar_capacity, solar_missing = build_state_cf_frames(config, states, selected, kind="solar")

    build_rows: list[dict[str, object]] = []
    metadata_rows: list[dict[str, object]] = []
    summary_rows: list[dict[str, object]] = []
    for state in states:
        started = time.time()
        state_name = ABBREVIATION_TO_STATE.get(state, state)
        missing = sorted(set(load_missing.get(state, ())) | set(wind_missing.get(state, ())) | set(solar_missing.get(state, ())))
        coverage_row = coverage.get(state, {})
        if not coverage_row.get("modeled_load_bas", ""):
            missing = sorted({*missing, "no modeled load BA contributors remain after exclusions"})
        load_frame = load_frames.get(state, pd.DataFrame())
        wind_frame = wind_frames.get(state, pd.DataFrame())
        solar_frame = solar_frames.get(state, pd.DataFrame())
        wind_mw = float(wind_capacity.get(state, 0.0))
        solar_mw = float(solar_capacity.get(state, 0.0))
        scenario = build_state_scenario_frame(
            load_frame,
            wind_frame,
            solar_frame,
            wind_installed_mw=wind_mw,
            solar_installed_mw=solar_mw,
            generator_set=config.generator_set,
            split_wind_shares=config.net_load_config.split_wind_shares,
            include_eia860_operable=config.net_load_config.include_eia860_operable,
        )
        load_path = state_load_path(config, state, selected)
        wind_path = state_cf_path(config, state, selected, kind="wind")
        solar_path = state_cf_path(config, state, selected, kind="solar")
        output_path = state_scenario_metrics_path(config, state, selected)
        if not load_frame.empty:
            _write_state_table(load_frame, load_path)
        if not wind_frame.empty:
            _write_state_table(wind_frame, wind_path)
        if not solar_frame.empty:
            _write_state_table(solar_frame, solar_path)
        if not scenario.empty:
            _write_state_table(scenario, output_path)
        has_load = any(column.startswith("load_mw__") for column in scenario.columns)
        has_wind = wind_mw > 0 and "wind_cf" in scenario.columns
        has_solar = solar_mw > 0 and "solar_cf" in scenario.columns
        state_type = classify_state_type(has_load=has_load, has_wind=has_wind, has_solar=has_solar, incomplete=bool(missing))
        peak_load = float(load_frame["load_mw__raw"].max()) if "load_mw__raw" in load_frame else np.nan
        average_load = float(load_frame["load_mw__raw"].mean()) if "load_mw__raw" in load_frame else np.nan
        summary = {
            "state_abbr": state,
            "state_name": state_name,
            "state_type": state_type,
            "has_load": has_load,
            "has_wind": has_wind,
            "has_solar": has_solar,
            "has_renewable": has_wind or has_solar,
            "wind_installed_mw": wind_mw,
            "solar_installed_mw": solar_mw,
            "total_renew_installed_mw": wind_mw + solar_mw,
            "peak_load_mw": peak_load,
            "average_load_mw": average_load,
            "output_path": output_path,
        }
        summary_rows.append(summary)
        metadata_rows.extend(_state_metadata_rows(config, selected, scenario, summary))
        missing_required_load_bas = _missing_load_bas(missing)
        build_rows.append(
            {
                "state_abbr": state,
                "state_name": state_name,
                "status": "incomplete" if missing else ("ok" if not scenario.empty else "skipped"),
                "skip_or_failure_reason": "|".join(missing),
                "modeled_load_bas": coverage_row.get("modeled_load_bas", ""),
                "excluded_load_bas": coverage_row.get("excluded_load_bas", ""),
                "missing_required_load_bas": "|".join(missing_required_load_bas),
                "population_weighting_method": config.population_weighting_method,
                "state_load_coverage_note": coverage_row.get("state_load_coverage_note", ""),
                "output_path": str(output_path if not scenario.empty else ""),
                "load_path": str(load_path if not load_frame.empty else ""),
                "wind_cf_path": str(wind_path if not wind_frame.empty else ""),
                "solar_cf_path": str(solar_path if not solar_frame.empty else ""),
                "wind_installed_mw": wind_mw,
                "solar_installed_mw": solar_mw,
                "state_type": state_type,
                "scenarios_written": "|".join(scenario["scenario"].drop_duplicates().astype(str)) if not scenario.empty else "",
                "rows_written": len(scenario),
                "elapsed_seconds": round(time.time() - started, 3),
            }
        )

    build_manifest = state_build_manifest_path(config, selected)
    build_manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(build_rows, columns=STATE_BUILD_MANIFEST_COLUMNS).to_csv(build_manifest, index=False)
    state_metadata_manifest_path(config, selected).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(metadata_rows, columns=STATE_METADATA_COLUMNS).to_csv(state_metadata_manifest_path(config, selected), index=False)
    pd.DataFrame(scaling_rows, columns=STATE_SCALING_COLUMNS).to_csv(state_load_scaling_manifest_path(config, selected), index=False)
    if config.build_pool:
        build_state_pool_outputs(config, pd.DataFrame(summary_rows), selected)
    return build_manifest


def _write_state_table(frame: pd.DataFrame, path: Path) -> None:
    """Write a state hourly product using the state-product file format."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".csv":
        frame.to_csv(path, index=False)
        return
    frame.to_parquet(path, index=False, compression=STATE_PARQUET_COMPRESSION)


def _read_state_table(path: Path, *, columns: list[str] | None = None) -> pd.DataFrame:
    """Read a state hourly product from Parquet, with legacy CSV fallback."""

    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, usecols=columns)
    return pd.read_parquet(path, columns=columns)


def _read_state_columns(path: Path) -> list[str]:
    """Return state hourly product columns without loading the full table."""

    if path.suffix.lower() == ".csv":
        return list(pd.read_csv(path, nrows=0).columns)
    return list(pq.read_schema(path).names)


def state_county_weights(
    county_mapping_path: Path,
    population_path: Path,
    *,
    miso_subregions: tuple[str, ...],
    include_dc: bool = True,
    population_year: int = 2020,
    excluded_load_bas: tuple[str, ...] = (),
) -> pd.DataFrame:
    """Return county rows with population shares within each BA/subregion."""

    mapping = pd.read_csv(county_mapping_path)
    population = _read_population_for_year(population_path, population_year)
    required_mapping = {"State_Name", "County_FIPS", "County_Name", "BA_Code"}
    missing_mapping = sorted(required_mapping - set(mapping.columns))
    if missing_mapping:
        raise ValueError(f"{county_mapping_path} is missing required columns: {', '.join(missing_mapping)}")
    mapping = mapping.loc[:, ["State_Name", "County_FIPS", "County_Name", "BA_Code"]].drop_duplicates()
    mapping["county_FIPS"] = pd.to_numeric(mapping["County_FIPS"], errors="coerce").astype("Int64")
    mapping["ba_code"] = mapping["BA_Code"].astype(str).str.strip().str.upper()
    mapping = mapping[~mapping["ba_code"].isin(MISO_TOTAL_CODES)].copy()
    if excluded_load_bas:
        mapping = mapping[~mapping["ba_code"].isin(excluded_load_bas)].copy()
    missing_miso_subregions = sorted(set(miso_subregions) - set(mapping["ba_code"]))
    if missing_miso_subregions:
        raise ValueError(f"county mapping is missing MISO subregion code(s): {', '.join(missing_miso_subregions)}")
    merged = mapping.merge(population, on="county_FIPS", how="left")
    merged["state_abbr"] = merged["State_Name"].map(STATE_ABBREVIATIONS)
    if not include_dc:
        merged = merged[merged["state_abbr"].ne("DC")].copy()
    if merged[["state_abbr", "Population"]].isna().any().any():
        raise ValueError("county mapping could not be joined to state abbreviations and population for every row.")
    merged["BA_Population_Sum"] = merged.groupby("ba_code")["Population"].transform("sum")
    merged = merged[merged["BA_Population_Sum"] > 0].copy()
    merged["BA_Population_Fraction"] = merged["Population"] / merged["BA_Population_Sum"]
    merged["pop_2020"] = merged["Population"]
    merged["county_share_of_ba"] = merged["BA_Population_Fraction"]
    return merged.rename(columns={"State_Name": "state_name", "County_Name": "county_name"}).loc[
        :,
        [
            "state_abbr",
            "state_name",
            "county_FIPS",
            "county_name",
            "ba_code",
            "Population",
            "BA_Population_Sum",
            "BA_Population_Fraction",
            "pop_2020",
            "county_share_of_ba",
        ],
    ]


def _read_population_for_year(population_path: Path, population_year: int) -> pd.DataFrame:
    """Read either TELL-shaped long population or the legacy wide population table."""

    population = pd.read_csv(population_path)
    tell_columns = {"County_FIPS", "Year", "Population"}
    if tell_columns.issubset(population.columns):
        subset = population[pd.to_numeric(population["Year"], errors="coerce").eq(int(population_year))].copy()
        if subset.empty:
            raise ValueError(f"{population_path} has no population rows for {population_year}.")
        subset = subset.loc[:, ["County_FIPS", "Population"]].rename(columns={"County_FIPS": "county_FIPS"})
    else:
        fips_column = "county_FIPS" if "county_FIPS" in population.columns else "County_FIPS" if "County_FIPS" in population.columns else None
        population_column = f"pop_{population_year}" if f"pop_{population_year}" in population.columns else "pop_2020" if "pop_2020" in population.columns else None
        if fips_column is None or population_column is None:
            raise ValueError(
                f"{population_path} must contain either County_FIPS, Year, Population "
                f"or county_FIPS and pop_{population_year}/pop_2020."
            )
        subset = population.loc[:, [fips_column, population_column]].rename(columns={fips_column: "county_FIPS", population_column: "Population"})
    subset["county_FIPS"] = pd.to_numeric(subset["county_FIPS"], errors="coerce").astype("Int64")
    subset["Population"] = pd.to_numeric(subset["Population"], errors="coerce")
    if subset[["county_FIPS", "Population"]].isna().any().any():
        raise ValueError(f"{population_path} has missing county_FIPS or Population values for {population_year}.")
    return subset.drop_duplicates("county_FIPS")


def _state_load_coverage(all_weights: pd.DataFrame, modeled_weights: pd.DataFrame, *, excluded_load_bas: tuple[str, ...]) -> dict[str, dict[str, str]]:
    """Summarize modeled and excluded BA contributors by state."""

    excluded = set(excluded_load_bas)
    states = sorted(set(all_weights["state_abbr"].astype(str)) | set(modeled_weights["state_abbr"].astype(str)))
    rows: dict[str, dict[str, str]] = {}
    for state in states:
        all_bas = set(all_weights.loc[all_weights["state_abbr"].eq(state), "ba_code"].astype(str))
        modeled_bas = sorted(set(modeled_weights.loc[modeled_weights["state_abbr"].eq(state), "ba_code"].astype(str)))
        excluded_bas = sorted(all_bas & excluded)
        if modeled_bas and excluded_bas:
            note = "excluded non-load/out-of-scope BA contributors are not required for state load construction"
        elif modeled_bas:
            note = "all mapped BA contributors are modeled load contributors"
        elif excluded_bas:
            note = "no modeled load BA contributors remain after exclusions"
        else:
            note = "no mapped BA contributors"
        rows[state] = {
            "modeled_load_bas": "|".join(modeled_bas),
            "excluded_load_bas": "|".join(excluded_bas),
            "state_load_coverage_note": note,
        }
    return rows


def _missing_load_bas(missing_reasons: list[str]) -> list[str]:
    bas = set()
    for reason in missing_reasons:
        parts = str(reason).split()
        if len(parts) >= 3 and parts[0] == "missing" and parts[1] == "load":
            bas.add(parts[2])
    return sorted(bas)


def read_gcam_state_targets(gcam_data_dir: Path, *, states: tuple[str, ...], years: tuple[int, ...]) -> pd.DataFrame:
    """Read all GCAM-USA annual state-demand targets and interpolate target years."""

    rows: list[dict[str, object]] = []
    paths = sorted(gcam_data_dir.glob("electricity_demand_*.csv"))
    if not paths:
        raise FileNotFoundError(f"No GCAM-USA electricity demand CSVs found in {gcam_data_dir}.")
    for path in paths:
        load_case = f"gcam_{path.stem.removeprefix('electricity_demand_')}"
        frame = pd.read_csv(path)
        required = {"region", "subRegion", "param", "x", "value"}
        missing = sorted(required - set(frame.columns))
        if missing:
            raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
        subset = frame[
            frame["param"].eq("elecFinalBySecTWh")
            & frame["region"].eq("USA")
            & frame["subRegion"].astype(str).isin(states)
        ].copy()
        subset["x"] = pd.to_numeric(subset["x"], errors="coerce")
        subset["value"] = pd.to_numeric(subset["value"], errors="coerce")
        for state, group in subset.dropna(subset=["x", "value"]).groupby("subRegion"):
            ordered = group.sort_values("x")
            for year in years:
                rows.append(
                    {
                        "state_abbr": str(state),
                        "year": int(year),
                        "load_case": load_case,
                        "gcam_state_annual_load_twh": float(np.interp(int(year), ordered["x"], ordered["value"])),
                    }
                )
    return pd.DataFrame(rows)


def build_state_load_frames(
    config: StateMetricsConfig,
    weights: pd.DataFrame,
    gcam_targets: pd.DataFrame,
    years: tuple[int, ...],
) -> tuple[dict[str, pd.DataFrame], dict[str, list[str]], list[dict[str, object]]]:
    """Aggregate BA/subregion load to states and add raw plus GCAM load columns."""

    states = tuple(sorted(weights["state_abbr"].drop_duplicates()))
    state_names = weights.drop_duplicates("state_abbr").set_index("state_abbr")["state_name"].to_dict()
    state_year_frames = {state: [] for state in states}
    missing = {state: [] for state in states}
    state_shares = weights.groupby(["ba_code", "state_abbr"], as_index=False).agg(state_share=("BA_Population_Fraction", "sum"))
    for year in years:
        year_sums: dict[str, pd.Series] = {}
        window = source_window_for_year(config.net_load_config, year)
        for ba, shares in state_shares.groupby("ba_code"):
            if ba in MISO_TOTAL_CODES:
                raise ValueError(f"state load construction cannot use {ba}; use MISO subregions only.")
            path = load_csv_path(config.net_load_config, ba, year, window)
            if not path.exists():
                for state in shares["state_abbr"].astype(str):
                    missing[state].append(f"missing load {ba} {year}: {path}")
                continue
            load = _read_load_csv(path).set_index("time_utc")["load_mw"].astype(float)
            for row in shares.itertuples(index=False):
                scaled = load * float(row.state_share)
                year_sums[row.state_abbr] = scaled if row.state_abbr not in year_sums else year_sums[row.state_abbr].add(scaled, fill_value=0.0)
        for state, series in year_sums.items():
            state_year_frames[state].append(pd.DataFrame({"time_utc": series.index, "load_mw__raw": series.to_numpy(dtype=float)}))

    frames: dict[str, pd.DataFrame] = {}
    scaling_rows: list[dict[str, object]] = []
    for state, chunks in state_year_frames.items():
        if not chunks:
            frames[state] = pd.DataFrame()
            continue
        frame = pd.concat(chunks, ignore_index=True).sort_values("time_utc").reset_index(drop=True)
        frame["year"] = pd.to_datetime(frame["time_utc"], utc=True).dt.year.astype(int)
        raw_twh = frame.groupby("year")["load_mw__raw"].sum() / 1_000_000.0
        for year, raw_value in raw_twh.items():
            scaling_rows.append(
                _scaling_row(
                    state,
                    state_names.get(state, state),
                    int(year),
                    "raw",
                    raw_value,
                    raw_value,
                    1.0,
                    population_source=_population_manifest_source(config),
                    population_year=config.population_year,
                    population_weighting_method=config.population_weighting_method,
                )
            )
        state_targets = gcam_targets[gcam_targets["state_abbr"].eq(state)]
        for load_case, targets in state_targets.groupby("load_case"):
            factor_by_year: dict[int, float] = {}
            for row in targets.itertuples(index=False):
                raw_value = float(raw_twh.get(int(row.year), np.nan))
                factor = float(row.gcam_state_annual_load_twh) / raw_value if raw_value > 0 else np.nan
                factor_by_year[int(row.year)] = factor
                scaling_rows.append(
                    _scaling_row(
                        state,
                        state_names.get(state, state),
                        int(row.year),
                        str(load_case),
                        raw_value,
                        float(row.gcam_state_annual_load_twh),
                        factor,
                        population_source=_population_manifest_source(config),
                        population_year=config.population_year,
                        population_weighting_method=config.population_weighting_method,
                    )
                )
            frame[f"load_mw__{load_case}"] = frame["load_mw__raw"] * frame["year"].map(factor_by_year)
        frames[state] = frame.drop(columns="year")
    return frames, missing, scaling_rows


def build_state_cf_frames(
    config: StateMetricsConfig,
    states: tuple[str, ...],
    years: tuple[int, ...],
    *,
    kind: str,
) -> tuple[dict[str, pd.DataFrame], dict[str, float], dict[str, list[str]]]:
    """Aggregate site-level H5 CF to nameplate-weighted state CF."""

    if kind not in {"wind", "solar"}:
        raise ValueError(f"Unsupported renewable kind: {kind!r}")
    states_set = set(states)
    year_chunks = {state: [] for state in states}
    yearly_capacity: dict[str, list[float]] = {state: [] for state in states}
    missing = {state: [] for state in states}
    for year in years:
        time_index: pd.DatetimeIndex | None = None
        numerator: dict[str, np.ndarray] = {}
        capacity: dict[str, float] = {}
        window = source_window_for_year(config.net_load_config, year)
        for ba in _renewable_source_bas(config.net_load_config):
            h5_path = site_cf_h5_path(config.net_load_config, ba, year, window, kind=kind)
            regrid_path = regridded_capacity_path(config.net_load_config, ba, window, kind=kind)
            if not h5_path.exists():
                if regrid_path.exists() and _regridded_capacity_sum(regrid_path, kind=kind) > 0:
                    for state in states:
                        missing[state].append(f"missing {kind} site CF {ba} {year}: {h5_path}")
                continue
            if not regrid_path.exists():
                for state in states:
                    missing[state].append(f"missing {kind} site metadata {ba} {year}: {regrid_path}")
                continue
            metadata = _read_site_metadata(regrid_path, kind=kind)
            with h5py.File(h5_path, "r") as h5_file:
                dataset = window.wind_cf_dataset if kind == "wind" else window.solar_cf_dataset
                if dataset not in h5_file:
                    raise KeyError(f"{h5_path} is missing dataset {dataset}.")
                gids = np.asarray(h5_file["gids"][:], dtype="int64")
                h5_nameplate = np.asarray(h5_file["nameplate_mw"][:], dtype=float)
                _validate_static_site_h5(h5_file, metadata, path=h5_path, regrid_path=regrid_path, kind=kind)
                values = np.asarray(h5_file[dataset][:], dtype=float)
                times = pd.to_datetime(_decode_strings(h5_file["time_utc"][:]), utc=True)
            if time_index is None:
                time_index = pd.DatetimeIndex(times)
            elif not pd.DatetimeIndex(times).equals(time_index):
                raise ValueError(f"{h5_path} does not align with the state {kind} time index for {year}.")
            if values.shape[1] == 0:
                continue
            joined = pd.DataFrame({"gid": gids, "h5_nameplate_mw": h5_nameplate}).merge(metadata, on="gid", how="left")
            joined["state_abbr"] = joined["state_abbr"].astype(str)
            for state in sorted(set(joined["state_abbr"]) & states_set):
                mask = joined["state_abbr"].eq(state).to_numpy()
                if not mask.any():
                    continue
                state_weights = joined.loc[mask, "nameplate_mw"].to_numpy(dtype=float)
                state_capacity = float(np.nansum(state_weights))
                if state_capacity <= 0:
                    continue
                weighted = values[:, mask] @ state_weights
                numerator[state] = weighted if state not in numerator else numerator[state] + weighted
                capacity[state] = capacity.get(state, 0.0) + state_capacity
        for state in states:
            cap = float(capacity.get(state, 0.0))
            if cap <= 0 or time_index is None:
                continue
            yearly_capacity[state].append(cap)
            cf = numerator[state] / cap
            if kind == "wind":
                cf = cf * (1.0 - config.net_load_config.wind_loss_pct / 100.0)
            else:
                cf = cf * (1.0 - config.net_load_config.solar_loss_pct / 100.0)
            year_chunks[state].append(pd.DataFrame({"time_utc": time_index, f"{kind}_cf": cf}))
    frames = {
        state: pd.concat(chunks, ignore_index=True).sort_values("time_utc").reset_index(drop=True) if chunks else pd.DataFrame()
        for state, chunks in year_chunks.items()
    }
    capacities = {
        state: _collapse_capacity(values, state=state, kind=kind, tolerance=config.net_load_config.capacity_tolerance_mw)
        for state, values in yearly_capacity.items()
    }
    return frames, capacities, missing


def build_state_scenario_frame(
    load_frame: pd.DataFrame,
    wind_frame: pd.DataFrame,
    solar_frame: pd.DataFrame,
    *,
    wind_installed_mw: float,
    solar_installed_mw: float,
    generator_set: str,
    split_wind_shares: tuple[float, ...],
    include_eia860_operable: bool,
) -> pd.DataFrame:
    """Expand one state load/CF frame into wide-load scenario metrics."""

    base: pd.DataFrame | None = None
    if not load_frame.empty:
        base = load_frame.copy()
    if wind_installed_mw > 0:
        base = wind_frame.copy() if base is None else base.merge(wind_frame, on="time_utc", how="inner")
    if solar_installed_mw > 0:
        base = solar_frame.copy() if base is None else base.merge(solar_frame, on="time_utc", how="inner")
    if base is None or base.empty:
        return pd.DataFrame()
    load_columns = [column for column in base.columns if column.startswith("load_mw__")]
    frames = []
    for scenario, _label, wind_capacity, solar_capacity in _scenario_specs(
        wind_installed_mw,
        solar_installed_mw,
        split_wind_shares=split_wind_shares,
        include_eia860_operable=include_eia860_operable,
        installed_scenario_name=installed_scenario_name(generator_set, "STATE"),
    ):
        total_capacity = float(wind_capacity + solar_capacity)
        out = pd.DataFrame({"time_utc": pd.to_datetime(base["time_utc"], utc=True), "scenario": scenario})
        renewable_mw = 0.0
        if wind_installed_mw > 0 and "wind_cf" in base.columns:
            out["wind_cf"] = base["wind_cf"].astype(float).to_numpy()
            out["wind_mw"] = out["wind_cf"] * float(wind_capacity)
            renewable_mw = renewable_mw + out["wind_mw"]
        if solar_installed_mw > 0 and "solar_cf" in base.columns:
            out["solar_cf"] = base["solar_cf"].astype(float).to_numpy()
            out["solar_mw"] = out["solar_cf"] * float(solar_capacity)
            renewable_mw = renewable_mw + out["solar_mw"]
        if total_capacity > 0:
            out["renew_cf_equiv"] = renewable_mw / total_capacity
        for column in load_columns:
            out[column] = base[column].astype(float).to_numpy()
            out[column.replace("load_mw__", "net_load_mw__")] = out[column] - (renewable_mw if total_capacity > 0 else 0.0)
        frames.append(out)
    columns = ["time_utc", "scenario", "wind_cf", "solar_cf", "wind_mw", "solar_mw", "renew_cf_equiv"]
    if load_columns:
        for column in load_columns:
            columns.extend([column, column.replace("load_mw__", "net_load_mw__")])
    return pd.concat(frames, ignore_index=True).loc[:, lambda frame: [column for column in columns if column in frame.columns]]


def build_state_pool_outputs(config: StateMetricsConfig, summaries: pd.DataFrame, years: tuple[int, ...]) -> None:
    """Build pooled all-state scenario metrics for each configured load case."""

    load_cases = _resolved_pool_load_cases(config)
    member_rows: list[dict[str, object]] = []
    for load_case in load_cases:
        load_column = f"load_mw__{load_case}"
        net_column = f"net_load_mw__{load_case}"
        eligible_states = []
        for row in summaries.itertuples(index=False):
            path = Path(row.output_path)
            has_net = False
            reason = ""
            if row.state_type == "incomplete":
                reason = "incomplete state product"
            elif not path.exists():
                reason = "missing state scenario metrics"
            else:
                columns = _read_state_columns(path)
                has_net = load_column in columns and net_column in columns
                reason = "" if has_net else f"missing {load_column}/{net_column}"
            eligible = not reason
            if eligible:
                eligible_states.append(str(row.state_abbr))
            member_rows.append(
                {
                    "state_abbr": row.state_abbr,
                    "state_name": row.state_name,
                    "load_case": load_case,
                    "state_type": row.state_type,
                    "has_load": bool(row.has_load),
                    "has_wind": bool(row.has_wind),
                    "has_solar": bool(row.has_solar),
                    "has_net_load": bool(has_net),
                    "pool_eligible": bool(eligible),
                    "exclusion_reason": reason,
                }
            )
        if config.strict_all_50_plus_dc and len(eligible_states) != 51:
            raise RuntimeError(f"{load_case} strict state pool expected 50 states plus DC, found {len(eligible_states)} eligible.")
        if eligible_states:
            _write_one_state_pool(config, summaries[summaries["state_abbr"].isin(eligible_states)], years, load_case)
    state_pool_members_manifest_path(config, years).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(member_rows, columns=STATE_POOL_MEMBERS_COLUMNS).to_csv(state_pool_members_manifest_path(config, years), index=False)


def classify_state_type(*, has_load: bool, has_wind: bool, has_solar: bool, incomplete: bool = False) -> str:
    """Return the state-level equivalent of ba_type."""

    if incomplete:
        return "incomplete"
    if has_load and has_wind and has_solar:
        return "load + wind + solar"
    if has_load and has_wind:
        return "load + wind"
    if has_load and has_solar:
        return "load + solar"
    if has_load:
        return "load only"
    if has_wind or has_solar:
        return "renewable only"
    return "incomplete"


def state_load_path(config: StateMetricsConfig, state: str, years: tuple[int, ...]) -> Path:
    return config.local_data_root / "state_load" / "mixed" / config.source_bundle / f"{state}_{config.source_bundle}_{years[0]}_{years[-1]}_load.parquet"


def state_cf_path(config: StateMetricsConfig, state: str, years: tuple[int, ...], *, kind: str) -> Path:
    dataset = _period_cf_dataset(config, years, kind=kind)
    return (
        config.local_data_root
        / f"state_{kind}_cf"
        / "mixed"
        / config.source_bundle
        / config.generator_set
        / dataset
        / f"{state}_{config.source_bundle}_{years[0]}_{years[-1]}_{kind}_cf.parquet"
    )


def state_scenario_metrics_path(config: StateMetricsConfig, state: str, years: tuple[int, ...]) -> Path:
    return (
        _state_scenario_metrics_dir(config)
        / f"{state}_{config.source_bundle}_{years[0]}_{years[-1]}_scenario_metrics.parquet"
    )


def state_pool_output_path(config: StateMetricsConfig, years: tuple[int, ...], load_case: str) -> Path:
    return (
        config.local_data_root
        / "state_pooled_scenario_metrics"
        / "mixed"
        / config.source_bundle
        / config.generator_set
        / config.model_case
        / f"{config.pool_region_code}_{safe_slug(load_case)}_{config.source_bundle}_{years[0]}_{years[-1]}_scenario_metrics.parquet"
    )


def state_build_manifest_path(config: StateMetricsConfig, years: tuple[int, ...]) -> Path:
    return _state_scenario_metrics_dir(config) / f"state_metrics_build_manifest_{config.source_bundle}_{years[0]}_{years[-1]}.csv"


def state_metadata_manifest_path(config: StateMetricsConfig, years: tuple[int, ...]) -> Path:
    return config.paper_data_root / "manifests" / f"state_scenario_metric_metadata_manifest_{config.source_bundle}_{years[0]}_{years[-1]}.csv"


def state_load_scaling_manifest_path(config: StateMetricsConfig, years: tuple[int, ...]) -> Path:
    return config.paper_data_root / "manifests" / f"state_load_scaling_manifest_{config.source_bundle}_{years[0]}_{years[-1]}.csv"


def state_pool_members_manifest_path(config: StateMetricsConfig, years: tuple[int, ...]) -> Path:
    return config.paper_data_root / "manifests" / f"state_pool_members_manifest_{config.source_bundle}_{years[0]}_{years[-1]}.csv"


def _population_manifest_source(config: StateMetricsConfig) -> str:
    try:
        return str(config.population_path.relative_to(config.repo_root)).replace("\\", "/")
    except ValueError:
        return str(config.population_path)


def _state_scenario_metrics_dir(config: StateMetricsConfig) -> Path:
    return config.local_data_root / "state_scenario_metrics" / "mixed" / config.source_bundle / config.generator_set / config.model_case


def _write_one_state_pool(config: StateMetricsConfig, members: pd.DataFrame, years: tuple[int, ...], load_case: str) -> None:
    load_column = f"load_mw__{load_case}"
    frames = {}
    installed = installed_scenario_name(config.generator_set, "STATE")
    for row in members.itertuples(index=False):
        frame = _read_state_table(Path(row.output_path))
        frame = frame[frame["scenario"].astype(str).eq(installed)].copy()
        frame["time_utc"] = pd.to_datetime(frame["time_utc"], utc=True)
        frames[str(row.state_abbr)] = frame
    common_times = None
    for frame in frames.values():
        times = pd.DatetimeIndex(frame["time_utc"]).sort_values()
        common_times = times if common_times is None else common_times.intersection(times)
    if common_times is None or common_times.empty:
        return
    common_times = common_times.sort_values()
    pooled = pd.DataFrame({"time_utc": common_times})
    pooled_load = pd.Series(0.0, index=common_times)
    wind_mw = pd.Series(0.0, index=common_times)
    solar_mw = pd.Series(0.0, index=common_times)
    for frame in frames.values():
        indexed = frame.set_index("time_utc").reindex(common_times)
        pooled_load = pooled_load.add(indexed[load_column].astype(float), fill_value=0.0)
        if "wind_mw" in indexed:
            wind_mw = wind_mw.add(indexed["wind_mw"].astype(float).fillna(0.0), fill_value=0.0)
        if "solar_mw" in indexed:
            solar_mw = solar_mw.add(indexed["solar_mw"].astype(float).fillna(0.0), fill_value=0.0)
    installed_wind = float(members["wind_installed_mw"].sum())
    installed_solar = float(members["solar_installed_mw"].sum())
    pooled["load_mw"] = pooled_load.to_numpy(dtype=float)
    if installed_wind > 0:
        pooled["wind_cf"] = wind_mw.to_numpy(dtype=float) / installed_wind
    if installed_solar > 0:
        pooled["solar_cf"] = solar_mw.to_numpy(dtype=float) / installed_solar
    frames_out = []
    for scenario, _label, scenario_wind, scenario_solar in _scenario_specs(
        installed_wind,
        installed_solar,
        split_wind_shares=config.net_load_config.split_wind_shares,
        include_eia860_operable=config.net_load_config.include_eia860_operable,
        installed_scenario_name=installed,
    ):
        out = pd.DataFrame({"time_utc": pooled["time_utc"], "scenario": scenario, "load_mw": pooled["load_mw"]})
        renew = 0.0
        if "wind_cf" in pooled:
            out["wind_cf"] = pooled["wind_cf"]
            out["wind_mw"] = out["wind_cf"] * float(scenario_wind)
            renew = renew + out["wind_mw"]
        if "solar_cf" in pooled:
            out["solar_cf"] = pooled["solar_cf"]
            out["solar_mw"] = out["solar_cf"] * float(scenario_solar)
            renew = renew + out["solar_mw"]
        total = float(scenario_wind + scenario_solar)
        if total > 0:
            out["renew_cf_equiv"] = renew / total
        out["net_load_mw"] = out["load_mw"] - (renew if total > 0 else 0.0)
        frames_out.append(out)
    output = state_pool_output_path(config, years, load_case)
    _write_state_table(pd.concat(frames_out, ignore_index=True), output)


def _state_metadata_rows(
    config: StateMetricsConfig,
    years: tuple[int, ...],
    scenario: pd.DataFrame,
    summary: dict[str, object],
) -> list[dict[str, object]]:
    if scenario.empty:
        return []
    output_path = Path(summary["output_path"])
    source_path = f"data/{config.source_bundle}_{years[0]}_{years[-1]}/state_scenario_metrics/{output_path.name}"
    rows = []
    installed_wind = float(summary["wind_installed_mw"])
    installed_solar = float(summary["solar_installed_mw"])
    installed_total = installed_wind + installed_solar
    load_columns = [column for column in scenario.columns if column.startswith("load_mw__")]
    for column in load_columns:
        rows.append(_metadata_row(summary, column, installed_scenario_name(config.generator_set, "STATE"), source_path, installed_wind, installed_solar, installed_total))
    for name, group in scenario.groupby("scenario", sort=False):
        wind_capacity = np.nan
        solar_capacity = np.nan
        total_capacity = np.nan
        if "wind_mw" in group and "wind_cf" in group and group["wind_cf"].notna().any():
            ratios = group.loc[group["wind_cf"].abs() > 0, "wind_mw"] / group.loc[group["wind_cf"].abs() > 0, "wind_cf"]
            wind_capacity = float(ratios.median()) if not ratios.empty else 0.0
        if "solar_mw" in group and "solar_cf" in group and group["solar_cf"].notna().any():
            ratios = group.loc[group["solar_cf"].abs() > 0, "solar_mw"] / group.loc[group["solar_cf"].abs() > 0, "solar_cf"]
            solar_capacity = float(ratios.median()) if not ratios.empty else 0.0
        wind_capacity = 0.0 if not np.isfinite(wind_capacity) else wind_capacity
        solar_capacity = 0.0 if not np.isfinite(solar_capacity) else solar_capacity
        total_capacity = wind_capacity + solar_capacity
        for column in [col for col in group.columns if col.startswith("net_load_mw__")]:
            rows.append(_metadata_row(summary, f"{column}__{name}", str(name), source_path, wind_capacity, solar_capacity, total_capacity))
        if "renew_cf_equiv" in group:
            rows.append(_metadata_row(summary, f"renew_cf_equiv__{name}", str(name), source_path, wind_capacity, solar_capacity, total_capacity))
    return rows


def _metadata_row(
    summary: dict[str, object],
    metric: str,
    scenario: str,
    source_path: str,
    wind_capacity: float,
    solar_capacity: float,
    total_capacity: float,
) -> dict[str, object]:
    return {
        "state_abbr": summary["state_abbr"],
        "state_name": summary["state_name"],
        "metric": metric,
        "scenario": scenario,
        "source_path": source_path,
        "wind_capacity_mw": wind_capacity,
        "solar_capacity_mw": solar_capacity,
        "total_capacity_mw": total_capacity,
        "installed_wind_capacity_mw": summary["wind_installed_mw"],
        "installed_solar_capacity_mw": summary["solar_installed_mw"],
        "installed_total_capacity_mw": summary["total_renew_installed_mw"],
        "state_type": summary["state_type"],
        "has_load": summary["has_load"],
        "has_wind": summary["has_wind"],
        "has_solar": summary["has_solar"],
        "has_renewable": summary["has_renewable"],
        "peak_load_mw": summary["peak_load_mw"],
        "average_load_mw": summary["average_load_mw"],
    }


def _scaling_row(
    state: str,
    state_name: str,
    year: int,
    load_case: str,
    raw_twh: float,
    target_twh: float,
    factor: float,
    *,
    population_source: str,
    population_year: int,
    population_weighting_method: str,
) -> dict[str, object]:
    return {
        "state_abbr": state,
        "state_name": state_name,
        "year": int(year),
        "load_case": load_case,
        "population_source": population_source,
        "population_year": population_year,
        "population_weighting_method": population_weighting_method,
        "gcam_scenario": "" if load_case == "raw" else load_case.removeprefix("gcam_"),
        "gcam_target_year": "" if load_case == "raw" else int(year),
        "raw_state_annual_load_twh": raw_twh,
        "gcam_state_annual_load_twh": target_twh,
        "state_scaling_factor": factor,
    }


def _read_site_metadata(path: Path, *, kind: str) -> pd.DataFrame:
    frame = pd.read_csv(path)
    gid_col = _pick_column(frame, (f"sup3rcc_{kind}_gid", f"{kind}_gid", "gid"), required=True)
    state_col = _pick_column(frame, (f"sup3rcc_{kind}_state", f"{kind}_state", "state"), required=True)
    nameplate_col = _pick_column(frame, (f"sup3rcc_{kind}_nameplate", f"{kind}_nameplate", "nameplate_mw", "nameplate"), required=True)
    lat_col = _pick_column(frame, (f"sup3rcc_{kind}_lat", f"{kind}_lat", "latitude", "lat"), required=False)
    lon_col = _pick_column(frame, (f"sup3rcc_{kind}_lon", f"{kind}_lon", "longitude", "lon"), required=False)
    columns = [gid_col, state_col, nameplate_col]
    rename = {gid_col: "gid", state_col: "state", nameplate_col: "nameplate_mw"}
    if lat_col is not None:
        columns.append(lat_col)
        rename[lat_col] = "latitude"
    if lon_col is not None:
        columns.append(lon_col)
        rename[lon_col] = "longitude"
    out = frame.loc[:, columns].rename(columns=rename)
    out["gid"] = pd.to_numeric(out["gid"], errors="coerce").astype("Int64")
    out["nameplate_mw"] = pd.to_numeric(out["nameplate_mw"], errors="coerce").fillna(0.0)
    out["state_abbr"] = out["state"].map(_state_to_abbr_or_nan)
    if "latitude" not in out:
        out["latitude"] = np.nan
    else:
        out["latitude"] = pd.to_numeric(out["latitude"], errors="coerce")
    if "longitude" not in out:
        out["longitude"] = np.nan
    else:
        out["longitude"] = pd.to_numeric(out["longitude"], errors="coerce")
    out = out.dropna(subset=["gid"]).copy()
    out["gid"] = out["gid"].astype(int)
    if out["gid"].duplicated().any():
        states_per_gid = out.groupby("gid")["state_abbr"].nunique()
        mixed = states_per_gid[states_per_gid > 1]
        if not mixed.empty:
            sample = ", ".join(str(value) for value in mixed.index[:5])
            raise ValueError(f"{path} has {kind} gids assigned to multiple states: {sample}")

        def first_state_or_nan(values: pd.Series) -> object:
            non_null = values.dropna()
            return non_null.iloc[0] if not non_null.empty else np.nan

        out = (
            out.groupby("gid", as_index=False)
            .agg(
                state_abbr=("state_abbr", first_state_or_nan),
                nameplate_mw=("nameplate_mw", "sum"),
                latitude=("latitude", "first"),
                longitude=("longitude", "first"),
            )
        )
    return out.loc[:, ["gid", "state_abbr", "nameplate_mw", "latitude", "longitude"]]


def _validate_static_site_h5(
    h5_file: h5py.File,
    metadata: pd.DataFrame,
    *,
    path: Path,
    regrid_path: Path,
    kind: str,
) -> None:
    """Require site-CF H5 metadata to match the selected static regridded CSV."""

    h5_gids = np.asarray(h5_file["gids"][:], dtype="int64")
    expected_gids = metadata["gid"].to_numpy(dtype="int64")
    h5_set = set(h5_gids.tolist())
    expected_set = set(expected_gids.tolist())
    if len(h5_gids) != len(expected_gids) or h5_set != expected_set:
        missing = sorted(expected_set - h5_set)[:5]
        extra = sorted(h5_set - expected_set)[:5]
        raise ValueError(
            f"{path} {kind} gids do not match static regridded CSV {regrid_path}. "
            f"Missing from H5: {missing}; extra in H5: {extra}. "
            "Regenerate site-weather and site-CF H5 files from the selected EIA-860 regridded CSV."
        )

    expected = metadata.set_index("gid").loc[h5_gids]
    if "nameplate_mw" in h5_file:
        observed = np.asarray(h5_file["nameplate_mw"][:], dtype=float)
        expected_nameplate = expected["nameplate_mw"].to_numpy(dtype=float)
        if not np.allclose(observed, expected_nameplate, rtol=0.0, atol=1e-3):
            raise ValueError(f"{path} {kind} nameplate_mw does not match static regridded CSV {regrid_path}.")
    for key in ("latitude", "longitude"):
        if key not in h5_file:
            continue
        expected_values = expected[key].to_numpy(dtype=float)
        if np.isnan(expected_values).all():
            continue
        observed_values = np.asarray(h5_file[key][:], dtype=float)
        if not np.allclose(observed_values, expected_values, rtol=0.0, atol=1e-5, equal_nan=True):
            raise ValueError(f"{path} {kind} {key} does not match static regridded CSV {regrid_path}.")


def _regridded_capacity_sum(path: Path, *, kind: str) -> float:
    frame = pd.read_csv(path)
    if frame.empty:
        return 0.0
    column = _pick_column(frame, (f"sup3rcc_{kind}_nameplate", f"{kind}_nameplate", "nameplate_mw", "nameplate"), required=False)
    if column is None:
        return 0.0
    return float(pd.to_numeric(frame[column], errors="coerce").fillna(0.0).sum())


def _renewable_source_bas(config: NetLoadConfig) -> tuple[str, ...]:
    out = []
    for ba in config.bas:
        if ba == "MISO_SUBREGION_SUM" or ba.startswith("MISO_"):
            continue
        if ba not in out:
            out.append(ba)
    return tuple(out)


def _collapse_capacity(values: list[float], *, state: str, kind: str, tolerance: float) -> float:
    if not values:
        return 0.0
    array = np.asarray(values, dtype=float)
    if float(np.nanmax(array) - np.nanmin(array)) > tolerance:
        raise ValueError(f"{state} {kind} installed capacity changes within the selected period.")
    return float(array[0])


def _selected_years(config: StateMetricsConfig, years: set[int] | None) -> tuple[int, ...]:
    selected = config.years if years is None else tuple(year for year in config.years if year in years)
    if not selected:
        raise ConfigError("No state metric years selected.")
    return selected


def _selected_states(config: StateMetricsConfig) -> tuple[str, ...]:
    return config.states


def _parse_state_selection(include: object, exclude: object, *, include_dc: bool) -> tuple[str, ...]:
    exclude_set = set(_state_codes(exclude))
    if include in (None, "", ["ALL"]):
        states = sorted(ABBREVIATION_TO_STATE)
    else:
        tokens = _state_codes(include)
        states = sorted(ABBREVIATION_TO_STATE) if "ALL" in tokens else list(tokens)
    if not include_dc:
        exclude_set.add("DC")
    out = []
    for state in states:
        if state not in ABBREVIATION_TO_STATE:
            raise ConfigError(f"Unknown state code: {state}")
        if state not in exclude_set and state not in out:
            out.append(state)
    return tuple(out)


def _state_codes(raw: object) -> tuple[str, ...]:
    if raw in (None, ""):
        return tuple()
    if isinstance(raw, str):
        values = [raw]
    elif isinstance(raw, list):
        values = raw
    else:
        raise ConfigError("state selections must be strings or lists.")
    out = []
    for value in values:
        text = str(value).strip()
        if not text:
            continue
        if text.upper() == "ALL":
            out.append("ALL")
        else:
            out.append(_state_to_abbr(text))
    return tuple(out)


def _state_to_abbr(value: object) -> str:
    text = str(value).strip()
    if len(text) == 2 and text.upper() in ABBREVIATION_TO_STATE:
        return text.upper()
    if text in STATE_ABBREVIATIONS:
        return STATE_ABBREVIATIONS[text]
    raise ConfigError(f"Unknown state name/abbreviation: {value!r}")


def _state_to_abbr_or_nan(value: object) -> str | float:
    if pd.isna(value) or str(value).strip() == "":
        return np.nan
    try:
        return _state_to_abbr(value)
    except ConfigError:
        return np.nan


def _parse_ba_codes(raw: object) -> tuple[str, ...]:
    if raw in (None, ""):
        return ()
    if isinstance(raw, str):
        values = raw.replace(",", " ").split()
    elif isinstance(raw, list):
        values = raw
    else:
        raise ConfigError("BA code selections must be strings or lists.")
    return tuple(sorted({str(value).strip().upper() for value in values if str(value).strip()}))


def _parse_load_cases(raw: object) -> tuple[str, ...]:
    if raw in (None, ""):
        return ("ALL",)
    if isinstance(raw, str):
        return tuple(part.strip() for part in raw.split(",") if part.strip())
    if isinstance(raw, list):
        return tuple(str(value).strip() for value in raw if str(value).strip())
    raise ConfigError("pool.load_cases must be a string or list.")


def _resolved_pool_load_cases(config: StateMetricsConfig) -> tuple[str, ...]:
    if "ALL" not in {case.upper() for case in config.pool_load_cases}:
        return config.pool_load_cases
    paths = sorted(config.gcam_data_dir.glob("electricity_demand_*.csv"))
    return ("raw", *tuple(f"gcam_{path.stem.removeprefix('electricity_demand_')}" for path in paths))


def _period_cf_dataset(config: StateMetricsConfig, years: tuple[int, ...], *, kind: str) -> str:
    values = []
    for year in years:
        window = source_window_for_year(config.net_load_config, year)
        value = window.wind_cf_dataset if kind == "wind" else window.solar_cf_dataset
        if value not in values:
            values.append(value)
    return safe_slug("__".join(values))


def _pick_column(frame: pd.DataFrame, candidates: tuple[str, ...], *, required: bool) -> str | None:
    for candidate in candidates:
        if candidate in frame.columns:
            return candidate
    lowered = {column.lower(): column for column in frame.columns}
    for candidate in candidates:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    if required:
        raise ValueError(f"Could not find required column among: {', '.join(candidates)}")
    return None


def _decode_strings(values: np.ndarray) -> list[str]:
    return [value.decode("utf-8") if isinstance(value, bytes) else str(value) for value in values]


def _resolve_state_path(raw: object, base_dir: Path, *, repo_root: Path, default: Path) -> Path:
    if raw in (None, ""):
        return default
    path = resolve_path(str(raw), base_dir, repo_root=repo_root)
    return path or default
