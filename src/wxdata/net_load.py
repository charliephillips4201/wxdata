"""Config-driven net-load scenario products."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any

import h5py
import numpy as np
import pandas as pd

from wxdata.artifacts import (
    regridded_source_slug,
    safe_slug,
    source_model_slug,
    source_tree_parent,
)
from wxdata.config import (
    ConfigError,
    infer_repo_root,
    load_config_file,
    normalize_inputs_root,
    parse_bool,
    resolve_path,
)
from wxdata.miso import read_miso_site_map


DEFAULT_BAS_WITH_LOAD = (
    "AEC",
    "AECI",
    "AVA",
    "AZPS",
    "BANC",
    "BPAT",
    "CHPD",
    "CISO",
    "CPLE",
    "DOPD",
    "DUK",
    "EPE",
    "ERCO",
    "FMPP",
    "FPC",
    "FPL",
    "GCPD",
    "GVL",
    "HST",
    "IID",
    "IPCO",
    "ISNE",
    "JEA",
    "LDWP",
    "LGEE",
    "MISO",
    "MISO_0001",
    "MISO_0004",
    "MISO_0006",
    "MISO_0027",
    "MISO_0035",
    "MISO_8910",
    "NEVP",
    "NSB",
    "NWMT",
    "NYIS",
    "PACE",
    "PACW",
    "PGE",
    "PJM",
    "PNM",
    "PSCO",
    "PSEI",
    "SC",
    "SCEG",
    "SCL",
    "SEC",
    "SOCO",
    "SPA",
    "SRP",
    "SWPP",
    "TAL",
    "TEC",
    "TEPC",
    "TIDC",
    "TPWR",
    "TVA",
    "WACM",
    "WALC",
    "WAUW",
)
DEFAULT_MISO_SUBREGIONS = (
    "MISO_0001",
    "MISO_0004",
    "MISO_0006",
    "MISO_0027",
    "MISO_0035",
    "MISO_8910",
)
DEFAULT_RESOURCE_ONLY_RENEWABLE_BAS = (
    "AVRN",
    "CPLW",
    "GRIS",
    "GWA",
    "HECO",
    "NBSO",
    "SEPA",
    "WWA",
)
DEFAULT_CAPACITY_TOLERANCE_MW = 1e-3
CSV_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
SCENARIO_METRIC_COLUMNS = (
    "time_utc",
    "scenario",
    "load_mw",
    "wind_cf",
    "solar_cf",
    "wind_mw",
    "solar_mw",
    "net_load_mw",
    "renew_cf_equiv",
)
SCENARIO_MANIFEST_COLUMNS = (
    "ba",
    "analysis_period",
    "source_bundle",
    "start_year",
    "end_year",
    "wind_loss_pct",
    "solar_loss_pct",
    "scenario",
    "wind_installed_mw",
    "solar_installed_mw",
    "total_renew_installed_mw",
    "wind_share",
    "solar_share",
    "resource_mix",
    "rows_written",
    "output_path",
)
BUILD_MANIFEST_COLUMNS = (
    "ba",
    "analysis_period",
    "source_bundle",
    "start_year",
    "end_year",
    "status",
    "skip_or_failure_reason",
    "output_path",
    "wind_installed_mw",
    "solar_installed_mw",
    "resource_mix",
    "scenarios_written",
    "rows_written",
    "load_source_windows",
    "wind_source_windows",
    "solar_source_windows",
    "climate_model",
    "source_label",
    "generator_set",
    "renewable_model_case",
    "wind_cf_dataset",
    "solar_cf_dataset",
    "wind_loss_pct",
    "solar_loss_pct",
    "build_manifest_path",
    "scenario_manifest_path",
    "elapsed_seconds",
)


@dataclass(frozen=True)
class NetLoadSourceWindow:
    """One load/wind/solar source selection for a set of years."""

    years: tuple[int, ...]
    load_source: str
    wind_source: str
    solar_source: str
    wind_cf_dataset: str
    solar_cf_dataset: str
    climate_model: str | None = None
    source_label: str | None = None


@dataclass(frozen=True)
class NetLoadConfig:
    """Normalized net-load builder config."""

    config_path: Path
    repo_root: Path
    inputs_root: Path
    local_data_root: Path
    output_root: Path
    source_bundle: str
    start_year: int
    end_year: int
    generator_set: str
    wind_loss_pct: float
    solar_loss_pct: float
    ba_losses: dict[str, dict[str, float]]
    bas: tuple[str, ...]
    years: tuple[int, ...]
    source_windows: tuple[NetLoadSourceWindow, ...]
    include_eia860_operable: bool
    split_wind_shares: tuple[float, ...]
    include_miso_subregion_sum: bool
    miso_subregions: tuple[str, ...]
    miso_mapping_workbook: Path
    stop_on_capacity_mismatch: bool
    capacity_tolerance_mw: float
    dry_run: bool
    renewable_model_case_override: str | None = None


@dataclass(frozen=True)
class CapacityResult:
    """Installed-capacity value and source used to derive it."""

    capacity_mw: float
    path: Path | None
    source: str


class MissingLoadError(FileNotFoundError):
    """Raised when a BA/year cannot be built because load is missing."""


def load_net_load_config(path: str | Path) -> NetLoadConfig:
    """Load and normalize a net-load builder YAML config."""

    config_path = Path(path).resolve()
    data = load_config_file(config_path)
    base_dir = config_path.parent
    repo_root = infer_repo_root(base_dir)
    inputs_root = normalize_inputs_root(data, base_dir, repo_root)
    local_data_root = _resolve_required_path(
        data.get("local_data_root"),
        base_dir,
        local_data_root=None,
        repo_root=repo_root,
        inputs_root=inputs_root,
        default=Path(r"C:/wxdata_local/wxdata"),
    )
    output_root = _resolve_required_path(
        data.get("output_root"),
        base_dir,
        local_data_root=local_data_root,
        repo_root=repo_root,
        inputs_root=inputs_root,
        default=local_data_root / "scenario_metrics",
    )
    start_year, end_year, years = _parse_period_selection(data)
    source_windows = tuple(_parse_source_window(entry) for entry in _required_list(data, "source_windows"))
    source_bundle = str(data.get("source_bundle") or _derive_source_bundle(source_windows, years))
    scenarios = data.get("scenarios", {})
    scenarios = scenarios if isinstance(scenarios, dict) else {}
    if "include_installed_actual" in scenarios:
        raise ConfigError(
            "scenarios.include_installed_actual was renamed to "
            "scenarios.include_eia860_operable."
        )
    miso = data.get("miso", {})
    miso = miso if isinstance(miso, dict) else {}
    include_miso_sum = parse_bool(miso.get("include_subregion_sum"), default=False)
    subregions = _code_tuple(miso.get("subregions") or list(DEFAULT_MISO_SUBREGIONS))
    bas = _parse_ba_selection(data.get("bas"), include_miso_sum=include_miso_sum)
    mapping = _resolve_required_path(
        miso.get("mapping_workbook"),
        base_dir,
        local_data_root=local_data_root,
        repo_root=repo_root,
        inputs_root=inputs_root,
        default=inputs_root / "miso_subregions" / "eia860_2024_operable_miso_subregions.xlsx",
    )
    config = NetLoadConfig(
        config_path=config_path,
        repo_root=repo_root,
        inputs_root=inputs_root,
        local_data_root=local_data_root,
        output_root=output_root,
        source_bundle=safe_slug(source_bundle),
        start_year=start_year,
        end_year=end_year,
        generator_set=str(data.get("generator_set") or "eia860_2024_operable"),
        wind_loss_pct=_parse_loss_pct(data.get("wind_loss_pct", 0.0), field="wind_loss_pct"),
        solar_loss_pct=_parse_loss_pct(data.get("solar_loss_pct", 0.0), field="solar_loss_pct"),
        ba_losses=_parse_ba_losses(
            data.get("ba_losses"),
            global_wind_loss=_parse_loss_pct(data.get("wind_loss_pct", 0.0), field="wind_loss_pct"),
            global_solar_loss=_parse_loss_pct(data.get("solar_loss_pct", 0.0), field="solar_loss_pct"),
        ),
        bas=bas,
        years=years,
        source_windows=source_windows,
        include_eia860_operable=parse_bool(
            scenarios.get("include_eia860_operable"),
            default=True,
        ),
        split_wind_shares=tuple(float(value) for value in scenarios.get("split_wind_shares", (0, 0.25, 0.5, 0.75, 1))),
        include_miso_subregion_sum=include_miso_sum,
        miso_subregions=subregions,
        miso_mapping_workbook=mapping,
        stop_on_capacity_mismatch=parse_bool(miso.get("stop_on_capacity_mismatch"), default=True),
        capacity_tolerance_mw=float(miso.get("capacity_tolerance_mw", DEFAULT_CAPACITY_TOLERANCE_MW)),
        dry_run=parse_bool(data.get("dry_run"), default=False),
        renewable_model_case_override=(
            safe_slug(str(data["renewable_model_case"]))
            if data.get("renewable_model_case")
            else None
        ),
    )
    _validate_source_windows_cover_years(config)
    return config


def net_load_manifest_path(config: NetLoadConfig, *, years: set[int] | None = None) -> Path:
    """Return the manifest path for scenario-metric outputs."""

    selected = _selected_years(config, years)
    return _period_case_paths(config, selected)["build_manifest_path"]


def planned_net_load_builds(
    config: NetLoadConfig,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return a dry-run plan for configured scenario-metric builds."""

    rows: list[dict[str, object]] = []
    selected = _selected_years(config, years)
    paths = _period_case_paths(config, selected)
    for ba in config.bas:
        output_path = _period_output_path(config, ba, selected)
        reads: list[str] = []
        for year in selected:
            window = source_window_for_year(config, year)
            if ba == "MISO_SUBREGION_SUM":
                reads.extend(_miso_subregion_sum_reads(config, year, window))
            else:
                case_paths = _case_paths(config, ba, year, window)
                reads.extend(
                    [
                        str(case_paths["load_path"]),
                        str(case_paths["wind_cf_path"]),
                        str(case_paths["solar_cf_path"]),
                        str(case_paths["wind_capacity_path"]),
                        str(case_paths["solar_capacity_path"]),
                    ]
                )
        rows.append(
            {
                "label": f"{ba} scenario metrics {selected[0]}-{selected[-1]}",
                "region_code": ba,
                "ba": ba,
                "start_year": selected[0],
                "end_year": selected[-1],
                "analysis_period": analysis_period(config, selected),
                "status": "planned",
                "action": "create" if not output_path.exists() else "overwrite",
                "wind_loss_pct": _loss_pct_for(config, ba, "wind"),
                "solar_loss_pct": _loss_pct_for(config, ba, "solar"),
                "reads": sorted(dict.fromkeys(reads)),
                "writes": str(output_path),
                "output_csv": str(output_path),
                "scenario_manifest": str(paths["scenario_manifest_path"]),
                "build_manifest": str(paths["build_manifest_path"]),
                "expected_columns": SCENARIO_METRIC_COLUMNS,
            }
        )
    return rows


def build_net_load_outputs(
    config: NetLoadConfig,
    *,
    years: set[int] | None = None,
) -> Path:
    """Build configured scenario-metric CSVs and write a manifest."""

    rows: list[dict[str, object]] = []
    scenario_rows: list[dict[str, object]] = []
    errors: list[str] = []
    selected = _selected_years(config, years)
    for ba in config.bas:
        started_at = time.time()
        try:
            output_path, row, ba_scenario_rows = _build_period_output(config, ba, selected)
        except MissingLoadError as exc:
            row = _build_manifest_row(
                config,
                ba,
                selected,
                status="skipped",
                reason=str(exc),
            )
            ba_scenario_rows = []
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{ba} {selected[0]}-{selected[-1]}: {exc}")
            row = _build_manifest_row(
                config,
                ba,
                selected,
                status="error",
                reason=str(exc),
            )
            ba_scenario_rows = []
        else:
            row["output_path"] = str(output_path)
            row["elapsed_seconds"] = round(time.time() - started_at, 3)
        rows.append(row)
        scenario_rows.extend(ba_scenario_rows)

    manifest = net_load_manifest_path(config, years=years)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=BUILD_MANIFEST_COLUMNS).to_csv(manifest, index=False)
    scenario_manifest = _period_case_paths(config, selected)["scenario_manifest_path"]
    scenario_manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(scenario_rows, columns=SCENARIO_MANIFEST_COLUMNS).to_csv(scenario_manifest, index=False)
    error_rows = [row for row in rows if row.get("status") == "error"]
    if errors or error_rows:
        raise RuntimeError(f"Scenario-metric build had {len(error_rows) or len(errors)} error(s). See {manifest}.")
    return manifest


def source_window_for_year(config: NetLoadConfig, year: int) -> NetLoadSourceWindow:
    """Return the sole source window covering a year."""

    matches = [window for window in config.source_windows if int(year) in window.years]
    if not matches:
        raise ConfigError(f"No source window covers year {year}.")
    if len(matches) > 1:
        raise ConfigError(f"Multiple source windows cover year {year}.")
    return matches[0]


def build_scenario_frame(
    base_df: pd.DataFrame,
    *,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    wind_installed_mw: float,
    solar_installed_mw: float,
    split_wind_shares: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0),
    include_eia860_operable: bool = True,
    installed_scenario_name: str | None = None,
) -> pd.DataFrame:
    """Expand one hourly load/CF frame into installed and split scenario metrics."""

    installed_name = installed_scenario_name or f"installed_{int(year)}"
    scenarios = _scenario_specs(
        wind_installed_mw,
        solar_installed_mw,
        split_wind_shares=split_wind_shares,
        include_eia860_operable=include_eia860_operable,
        installed_scenario_name=installed_name,
    )

    has_load = "load_mw" in base_df.columns
    has_wind = float(wind_installed_mw) > 0
    has_solar = float(solar_installed_mw) > 0
    frames: list[pd.DataFrame] = []
    for scenario, _label, wind_cap, solar_cap in scenarios:
        total = float(wind_cap + solar_cap)
        frame = pd.DataFrame(
            {
                "time_utc": pd.to_datetime(base_df["time_utc"], utc=True),
                "scenario": scenario,
            }
        )
        if has_load:
            frame["load_mw"] = base_df["load_mw"].astype(float).to_numpy()
        if has_wind:
            if "wind_cf" not in base_df.columns:
                raise ValueError(f"{ba} scenario {scenario} requires wind_cf but it is missing.")
            frame["wind_cf"] = base_df["wind_cf"].astype(float).to_numpy()
            frame["wind_mw"] = frame["wind_cf"] * float(wind_cap)
        if has_solar:
            if "solar_cf" not in base_df.columns:
                raise ValueError(f"{ba} scenario {scenario} requires solar_cf but it is missing.")
            frame["solar_cf"] = base_df["solar_cf"].astype(float).to_numpy()
            frame["solar_mw"] = frame["solar_cf"] * float(solar_cap)
        if has_load and total > 0:
            wind_mw = frame["wind_mw"] if "wind_mw" in frame.columns else 0.0
            solar_mw = frame["solar_mw"] if "solar_mw" in frame.columns else 0.0
            frame["net_load_mw"] = frame["load_mw"].astype(float) - wind_mw - solar_mw
        if total > 0:
            wind_mw = frame["wind_mw"] if "wind_mw" in frame.columns else 0.0
            solar_mw = frame["solar_mw"] if "solar_mw" in frame.columns else 0.0
            frame["renew_cf_equiv"] = (wind_mw + solar_mw) / total
        columns = [column for column in SCENARIO_METRIC_COLUMNS if column in frame.columns]
        frames.append(frame.loc[:, columns])
    if not frames:
        return pd.DataFrame(columns=("time_utc", "scenario"))
    out = pd.concat(frames, ignore_index=True)
    out["time_utc"] = pd.to_datetime(out["time_utc"], utc=True)
    return out


def _build_period_output(
    config: NetLoadConfig,
    ba: str,
    years: tuple[int, ...],
) -> tuple[Path, dict[str, object], list[dict[str, object]]]:
    bases: list[pd.DataFrame] = []
    wind_capacity_results: list[CapacityResult] = []
    solar_capacity_results: list[CapacityResult] = []
    for year in years:
        window = source_window_for_year(config, year)
        if ba == "MISO_SUBREGION_SUM":
            base, wind_capacity, solar_capacity = _build_miso_subregion_sum_base(config, year, window)
        else:
            base, wind_capacity, solar_capacity = _build_ba_base(config, ba, year, window)
        bases.append(base)
        wind_capacity_results.append(wind_capacity)
        solar_capacity_results.append(solar_capacity)

    base_period = pd.concat(bases, ignore_index=True).sort_values("time_utc").reset_index(drop=True)
    wind_capacity = _collapse_period_capacity(wind_capacity_results, kind="wind", config=config, ba=ba, years=years)
    solar_capacity = _collapse_period_capacity(solar_capacity_results, kind="solar", config=config, ba=ba, years=years)

    hourly = build_scenario_frame(
        base_period,
        ba=ba,
        year=years[0],
        window=source_window_for_year(config, years[0]),
        wind_installed_mw=wind_capacity.capacity_mw,
        solar_installed_mw=solar_capacity.capacity_mw,
        split_wind_shares=config.split_wind_shares,
        include_eia860_operable=config.include_eia860_operable,
        installed_scenario_name=installed_scenario_name(config.generator_set, ba),
    )
    output_path = _period_output_path(config, ba, years)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    hourly.to_csv(output_path, index=False, date_format=CSV_TIME_FORMAT)
    scenarios = "|".join(str(value) for value in hourly["scenario"].drop_duplicates())
    row = _build_manifest_row(
        config,
        ba,
        years,
        status="ok",
        reason="",
        wind_capacity=wind_capacity,
        solar_capacity=solar_capacity,
        scenarios=scenarios,
        rows_written=len(hourly),
    )
    scenario_rows = _scenario_manifest_rows(
        config,
        ba,
        years,
        output_path,
        wind_installed_mw=wind_capacity.capacity_mw,
        solar_installed_mw=solar_capacity.capacity_mw,
        hourly=hourly,
    )
    return output_path, row, scenario_rows


def _build_ba_base(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
) -> tuple[pd.DataFrame, CapacityResult, CapacityResult]:
    wind_capacity = installed_capacity(config, ba, year, window, kind="wind")
    solar_capacity = installed_capacity(config, ba, year, window, kind="solar")
    load_path = load_csv_path(config, ba, year, window)
    if load_path.exists():
        base = _read_load_csv(load_path)
    elif wind_capacity.capacity_mw > 0 or solar_capacity.capacity_mw > 0:
        base = _resource_only_base(config, ba, year, window, wind_capacity, solar_capacity)
    else:
        raise MissingLoadError(f"Missing load forecast and renewable capacity for {ba}: {load_path}")

    if wind_capacity.capacity_mw > 0 and "wind_cf" not in base.columns:
        base = _merge_cf_for_kind(config, base, ba, year, window, kind="wind", capacity=wind_capacity)
    if solar_capacity.capacity_mw > 0 and "solar_cf" not in base.columns:
        base = _merge_cf_for_kind(config, base, ba, year, window, kind="solar", capacity=solar_capacity)
    return base.sort_values("time_utc").reset_index(drop=True), wind_capacity, solar_capacity


def _resource_only_base(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    wind_capacity: CapacityResult,
    solar_capacity: CapacityResult,
) -> pd.DataFrame:
    base: pd.DataFrame | None = None
    for kind, capacity in (("wind", wind_capacity), ("solar", solar_capacity)):
        if capacity.capacity_mw <= 0:
            continue
        cf_path = weighted_cf_csv_path(config, ba, year, window, kind=kind)
        if not cf_path.exists():
            raise FileNotFoundError(f"Missing {kind} CF for resource-only BA {ba}: {cf_path}")
        cf = _read_cf_csv(cf_path, kind=kind)
        cf[f"{kind}_cf"] = cf[f"{kind}_cf"].astype(float) * _loss_multiplier(config, kind, ba=ba)
        base = cf if base is None else base.merge(cf, on="time_utc", how="inner")

    if base is None or base.empty:
        raise ValueError(f"No renewable CF timestamps for resource-only BA {ba} {year}.")
    return base


def _build_miso_subregion_sum_base(
    config: NetLoadConfig,
    year: int,
    window: NetLoadSourceWindow,
) -> tuple[pd.DataFrame, CapacityResult, CapacityResult]:
    if config.stop_on_capacity_mismatch:
        _validate_miso_capacity_sum(config, year, window)

    load_sum: pd.Series | None = None
    wind_mw_sum: pd.Series | None = None
    solar_mw_sum: pd.Series | None = None
    wind_capacity_total = 0.0
    solar_capacity_total = 0.0
    wind_paths: list[str] = []
    solar_paths: list[str] = []

    for subregion in config.miso_subregions:
        load_path = load_csv_path(config, subregion, year, window)
        if not load_path.exists():
            raise MissingLoadError(f"Missing MISO subregion load forecast: {load_path}")
        load = _read_load_csv(load_path).set_index("time_utc")["load_mw"].astype(float)
        load_sum = load if load_sum is None else load_sum.add(load, fill_value=0.0)

        wind_capacity = installed_capacity(config, subregion, year, window, kind="wind")
        solar_capacity = installed_capacity(config, subregion, year, window, kind="solar")
        wind_capacity_total += wind_capacity.capacity_mw
        solar_capacity_total += solar_capacity.capacity_mw
        wind_paths.append(str(wind_capacity.path or ""))
        solar_paths.append(str(solar_capacity.path or ""))

        if wind_capacity.capacity_mw > 0:
            wind_cf = _cf_series_for_kind(config, subregion, year, window, kind="wind", capacity=wind_capacity)
            wind_mw = wind_cf * wind_capacity.capacity_mw
            wind_mw_sum = wind_mw if wind_mw_sum is None else wind_mw_sum.add(wind_mw, fill_value=0.0)
        if solar_capacity.capacity_mw > 0:
            solar_cf = _cf_series_for_kind(config, subregion, year, window, kind="solar", capacity=solar_capacity)
            solar_mw = solar_cf * solar_capacity.capacity_mw
            solar_mw_sum = solar_mw if solar_mw_sum is None else solar_mw_sum.add(solar_mw, fill_value=0.0)

    if load_sum is None:
        raise MissingLoadError("No MISO subregion load forecasts were available.")
    index = load_sum.index.sort_values()
    if wind_mw_sum is not None:
        index = index.intersection(wind_mw_sum.index).sort_values()
    if solar_mw_sum is not None:
        index = index.intersection(solar_mw_sum.index).sort_values()
    wind_mw_sum = wind_mw_sum.reindex(index, fill_value=0.0) if wind_mw_sum is not None else pd.Series(0.0, index=index)
    solar_mw_sum = solar_mw_sum.reindex(index, fill_value=0.0) if solar_mw_sum is not None else pd.Series(0.0, index=index)
    base = pd.DataFrame(
        {
            "time_utc": index,
            "load_mw": load_sum.reindex(index).to_numpy(dtype=float),
            "wind_cf": wind_mw_sum.to_numpy(dtype=float) / wind_capacity_total if wind_capacity_total > 0 else 0.0,
            "solar_cf": solar_mw_sum.to_numpy(dtype=float) / solar_capacity_total if solar_capacity_total > 0 else 0.0,
        }
    )
    wind_capacity = CapacityResult(wind_capacity_total, None, "|".join(sorted(set(wind_paths))))
    solar_capacity = CapacityResult(solar_capacity_total, None, "|".join(sorted(set(solar_paths))))
    return base, wind_capacity, solar_capacity


def installed_capacity(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> CapacityResult:
    """Return installed wind/solar capacity for a BA/year/source."""

    if ba.startswith("MISO_"):
        h5_result = _capacity_from_miso_parent_h5(config, ba, year, window, kind=kind)
        if h5_result is not None:
            return h5_result
    if ba == "MISO_SUBREGION_SUM":
        total = 0.0
        paths: list[str] = []
        for subregion in config.miso_subregions:
            result = installed_capacity(config, subregion, year, window, kind=kind)
            total += result.capacity_mw
            paths.append(str(result.path or result.source))
        return CapacityResult(total, None, "|".join(paths))

    regrid = regridded_capacity_path(config, ba, window, kind=kind)
    if regrid.exists():
        return CapacityResult(_capacity_from_regridded_csv(regrid, window, kind=kind), regrid, "regridded_csv")

    h5_result = _capacity_from_site_cf_h5(config, ba, year, window, kind=kind)
    if h5_result is not None:
        return h5_result
    return CapacityResult(0.0, regrid, "missing_treated_as_zero")


def load_csv_path(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
) -> Path:
    source_name = source_model_slug(
        window.load_source,
        window.climate_model,
        source_label=window.source_label if window.load_source.startswith("sup3rcc") else None,
    )
    source_parent = source_tree_parent(
        window.load_source,
        year,
        climate_model=window.climate_model,
        source_label=source_name,
    )
    return config.local_data_root / "ba_load" / source_parent / f"{ba}_{source_name}_{year}.csv"


def weighted_cf_csv_path(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> Path:
    source = window.wind_source if kind == "wind" else window.solar_source
    source_name = _output_source_name(source, window)
    source_parent = source_tree_parent(
        source,
        year,
        climate_model=window.climate_model,
        source_label=source_name,
    )
    dataset = window.wind_cf_dataset if kind == "wind" else window.solar_cf_dataset
    return (
        config.local_data_root
        / "ba_cf"
        / source_parent
        / config.generator_set
        / dataset
        / f"{ba}_{kind}_{source_name}_{year}.csv"
    )


def site_cf_h5_path(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> Path:
    source = window.wind_source if kind == "wind" else window.solar_source
    source_name = _output_source_name(source, window)
    source_parent = source_tree_parent(
        source,
        year,
        climate_model=window.climate_model,
        source_label=source_name,
    )
    dataset = window.wind_cf_dataset if kind == "wind" else window.solar_cf_dataset
    parent_ba = "MISO" if ba.startswith("MISO_") or ba == "MISO_SUBREGION_SUM" else ba
    return (
        config.local_data_root
        / "site_cf"
        / source_parent
        / config.generator_set
        / dataset
        / f"{parent_ba}_{kind}_{source_name}_{year}.h5"
    )


def regridded_capacity_path(
    config: NetLoadConfig,
    ba: str,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> Path:
    source = window.wind_source if kind == "wind" else window.solar_source
    source_label = _regridded_source_name(source, window, kind=kind)
    return (
        config.inputs_root
        / "regridded_points"
        / config.generator_set
        / f"{ba}_{source_label}.csv"
    )


def _case_paths(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
) -> dict[str, Path]:
    return {
        "load_path": load_csv_path(config, ba, year, window),
        "wind_cf_path": weighted_cf_csv_path(config, ba, year, window, kind="wind"),
        "solar_cf_path": weighted_cf_csv_path(config, ba, year, window, kind="solar"),
        "wind_capacity_path": regridded_capacity_path(config, ba, window, kind="wind"),
        "solar_capacity_path": regridded_capacity_path(config, ba, window, kind="solar"),
    }


def _miso_subregion_sum_reads(
    config: NetLoadConfig,
    year: int,
    window: NetLoadSourceWindow,
) -> list[str]:
    reads: list[str] = []
    for subregion in config.miso_subregions:
        reads.extend(
            [
                str(load_csv_path(config, subregion, year, window)),
                str(weighted_cf_csv_path(config, subregion, year, window, kind="wind")),
                str(weighted_cf_csv_path(config, subregion, year, window, kind="solar")),
            ]
        )
    reads.append(str(site_cf_h5_path(config, "MISO", year, window, kind="wind")))
    reads.append(str(site_cf_h5_path(config, "MISO", year, window, kind="solar")))
    return reads


def _read_load_csv(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    time_col = _pick_column(frame, ("time_utc",), required=True)
    load_col = _pick_column(frame, ("load_mw",), required=True)
    out = frame.loc[:, [time_col, load_col]].rename(columns={time_col: "time_utc", load_col: "load_mw"})
    out["time_utc"] = pd.to_datetime(out["time_utc"], utc=True, errors="coerce")
    out["load_mw"] = pd.to_numeric(out["load_mw"], errors="coerce")
    return out.dropna(subset=["time_utc", "load_mw"]).drop_duplicates("time_utc", keep="last")


def _read_cf_csv(path: Path, *, kind: str) -> pd.DataFrame:
    frame = pd.read_csv(path)
    time_col = _pick_column(frame, ("time_utc",), required=True)
    cf_col = _pick_column(frame, (f"{kind}_cf",), required=True)
    out = frame.loc[:, [time_col, cf_col]].rename(columns={time_col: "time_utc", cf_col: f"{kind}_cf"})
    out["time_utc"] = pd.to_datetime(out["time_utc"], utc=True, errors="coerce")
    out[f"{kind}_cf"] = pd.to_numeric(out[f"{kind}_cf"], errors="coerce").fillna(0.0)
    return out.dropna(subset=["time_utc"]).drop_duplicates("time_utc", keep="last")


def _merge_cf_for_kind(
    config: NetLoadConfig,
    base: pd.DataFrame,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
    capacity: CapacityResult,
) -> pd.DataFrame:
    column = f"{kind}_cf"
    if capacity.capacity_mw <= 0:
        out = base.copy()
        out[column] = 0.0
        return out
    cf_path = weighted_cf_csv_path(config, ba, year, window, kind=kind)
    if not cf_path.exists():
        raise FileNotFoundError(f"Missing {kind} CF for nonzero capacity {capacity.capacity_mw:.3f} MW: {cf_path}")
    cf = _read_cf_csv(cf_path, kind=kind)
    cf[column] = cf[column].astype(float) * _loss_multiplier(config, kind, ba=ba)
    out = base.merge(cf, on="time_utc", how="inner")
    if out.empty:
        raise ValueError(f"No overlapping load and {kind} CF timestamps for {ba} {year}.")
    return out


def _cf_series_for_kind(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
    capacity: CapacityResult,
) -> pd.Series:
    load = _read_load_csv(load_csv_path(config, ba, year, window))
    index = pd.DatetimeIndex(load["time_utc"])
    if capacity.capacity_mw <= 0:
        return pd.Series(0.0, index=index)
    cf_path = weighted_cf_csv_path(config, ba, year, window, kind=kind)
    if not cf_path.exists():
        raise FileNotFoundError(f"Missing {kind} CF for nonzero capacity {capacity.capacity_mw:.3f} MW: {cf_path}")
    cf = _read_cf_csv(cf_path, kind=kind)
    return cf.set_index("time_utc")[f"{kind}_cf"].astype(float) * _loss_multiplier(config, kind, ba=ba)


def _capacity_from_regridded_csv(path: Path, window: NetLoadSourceWindow, *, kind: str) -> float:
    frame = pd.read_csv(path)
    if frame.empty:
        return 0.0
    source = window.wind_source if kind == "wind" else window.solar_source
    prefixes = [source]
    if source.startswith("sup3rcc"):
        prefixes = [f"sup3rcc_{kind}", "sup3rcc"]
    candidates = tuple(f"{prefix}_nameplate" for prefix in prefixes) + (
        "nameplate_mw",
        "nameplate",
    )
    column = _pick_column(frame, candidates, required=False)
    if column is None:
        nameplate_cols = [col for col in frame.columns if col.lower().endswith("_nameplate")]
        column = nameplate_cols[0] if len(nameplate_cols) == 1 else None
    if column is None:
        raise ValueError(f"Could not find nameplate column in {path}.")
    return float(pd.to_numeric(frame[column], errors="coerce").fillna(0.0).sum())


def _capacity_from_site_cf_h5(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> CapacityResult | None:
    path = site_cf_h5_path(config, ba, year, window, kind=kind)
    if not path.exists():
        return None
    with h5py.File(path, "r") as h5_file:
        capacity = _capacity_from_h5_handle(h5_file, ba)
    return CapacityResult(capacity, path, "site_cf_h5")


def _capacity_from_miso_parent_h5(
    config: NetLoadConfig,
    ba: str,
    year: int,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> CapacityResult | None:
    path = site_cf_h5_path(config, "MISO", year, window, kind=kind)
    if not path.exists():
        return None
    with h5py.File(path, "r") as h5_file:
        capacity = _capacity_from_h5_handle(h5_file, ba)
        if np.isnan(capacity):
            capacity = _capacity_from_miso_workbook(config, h5_file, ba, window, kind=kind)
    return CapacityResult(capacity, path, "miso_parent_site_cf_h5")


def _capacity_from_h5_handle(h5_file: h5py.File, ba: str) -> float:
    if "nameplate_mw" not in h5_file:
        return 0.0
    weights = np.asarray(h5_file["nameplate_mw"][:], dtype=float)
    if ba == "MISO":
        return float(np.nansum(weights))
    if ba == "MISO_SUBREGION_SUM":
        ba_values = set(DEFAULT_MISO_SUBREGIONS)
    else:
        ba_values = {ba}
    if "ba_code" not in h5_file:
        return float("nan")
    codes = _decode_strings(h5_file["ba_code"][:])
    mask = np.asarray([code in ba_values for code in codes], dtype=bool)
    return float(np.nansum(weights[mask]))


def _capacity_from_miso_workbook(
    config: NetLoadConfig,
    h5_file: h5py.File,
    ba: str,
    window: NetLoadSourceWindow,
    *,
    kind: str,
) -> float:
    if "gids" not in h5_file or "nameplate_mw" not in h5_file:
        raise KeyError("MISO H5 must contain gids and nameplate_mw for workbook mapping.")
    mapping = read_miso_site_map(config.miso_mapping_workbook)
    source = window.wind_source if kind == "wind" else window.solar_source
    source_key = _miso_mapping_source_key(source, window, kind=kind)
    subset = mapping[
        (mapping["generator_set"].astype(str) == config.generator_set)
        & (mapping["source_key"].astype(str) == source_key)
    ].copy()
    if subset.empty:
        raise ValueError(f"No MISO mapping rows for {config.generator_set} {source_key}.")
    subset["gid"] = pd.to_numeric(subset["gid"], errors="coerce").astype("Int64")
    target = set(config.miso_subregions if ba == "MISO_SUBREGION_SUM" else (ba,))
    subset = subset[subset["ba_code"].astype(str).isin(target)]
    gids = pd.Series(np.asarray(h5_file["gids"][:], dtype="int64"), name="gid")
    capacities = pd.Series(np.asarray(h5_file["nameplate_mw"][:], dtype=float), name="capacity_mw")
    frame = pd.concat([gids, capacities], axis=1)
    joined = frame.merge(subset[["gid", "ba_code"]], on="gid", how="left")
    return float(joined.loc[joined["ba_code"].notna(), "capacity_mw"].sum())


def _validate_miso_capacity_sum(
    config: NetLoadConfig,
    year: int,
    window: NetLoadSourceWindow,
) -> None:
    for kind in ("wind", "solar"):
        direct = installed_capacity(config, "MISO", year, window, kind=kind)
        summed = sum(
            installed_capacity(config, subregion, year, window, kind=kind).capacity_mw
            for subregion in config.miso_subregions
        )
        delta = abs(direct.capacity_mw - summed)
        if delta > config.capacity_tolerance_mw:
            raise ValueError(
                f"MISO {kind} capacity mismatch for {year}: direct={direct.capacity_mw:.6f} MW, "
                f"subregion_sum={summed:.6f} MW, delta={delta:.6f} MW."
            )


def _build_manifest_row(
    config: NetLoadConfig,
    ba: str,
    years: tuple[int, ...],
    *,
    status: str,
    reason: str,
    wind_capacity: CapacityResult | None = None,
    solar_capacity: CapacityResult | None = None,
    scenarios: str = "",
    rows_written: int = 0,
) -> dict[str, object]:
    paths = _period_case_paths(config, years)
    wind_capacity = wind_capacity or CapacityResult(0.0, None, "")
    solar_capacity = solar_capacity or CapacityResult(0.0, None, "")
    return {
        "ba": ba,
        "analysis_period": analysis_period(config, years),
        "source_bundle": config.source_bundle,
        "start_year": int(years[0]),
        "end_year": int(years[-1]),
        "status": status,
        "skip_or_failure_reason": reason,
        "output_path": str(_period_output_path(config, ba, years)),
        "wind_installed_mw": float(wind_capacity.capacity_mw),
        "solar_installed_mw": float(solar_capacity.capacity_mw),
        "resource_mix": _resource_mix(wind_capacity.capacity_mw, solar_capacity.capacity_mw),
        "scenarios_written": scenarios,
        "rows_written": int(rows_written),
        "load_source_windows": _source_window_summary(config, years, "load_source"),
        "wind_source_windows": _source_window_summary(config, years, "wind_source"),
        "solar_source_windows": _source_window_summary(config, years, "solar_source"),
        "climate_model": _period_metadata_value(config, years, "climate_model"),
        "source_label": _period_metadata_value(config, years, "source_label"),
        "generator_set": config.generator_set,
        "renewable_model_case": renewable_model_case(config),
        "wind_cf_dataset": _period_metadata_value(config, years, "wind_cf_dataset"),
        "solar_cf_dataset": _period_metadata_value(config, years, "solar_cf_dataset"),
        "wind_loss_pct": _loss_pct_for(config, ba, "wind"),
        "solar_loss_pct": _loss_pct_for(config, ba, "solar"),
        "build_manifest_path": str(paths["build_manifest_path"]),
        "scenario_manifest_path": str(paths["scenario_manifest_path"]),
    }


def analysis_period(config: NetLoadConfig, years: tuple[int, ...] | None = None) -> str:
    """Return the derived source/period label stored in manifests."""

    selected = years or config.years
    return f"{config.source_bundle}_{int(selected[0])}_{int(selected[-1])}"


def renewable_model_case(config: NetLoadConfig) -> str:
    """Return the derived renewable model/loss case label."""

    if config.renewable_model_case_override:
        return config.renewable_model_case_override
    return (
        f"{safe_slug(_period_metadata_value(config, config.years, 'wind_cf_dataset'))}"
        f"__{safe_slug(_period_metadata_value(config, config.years, 'solar_cf_dataset'))}"
        f"__wind_loss_{_loss_case_label(config, 'wind')}"
        f"__solar_loss_{_loss_case_label(config, 'solar')}"
    )


def _scenario_manifest_rows(
    config: NetLoadConfig,
    ba: str,
    years: tuple[int, ...],
    output_path: Path,
    *,
    wind_installed_mw: float,
    solar_installed_mw: float,
    hourly: pd.DataFrame,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    counts = hourly.groupby("scenario").size().to_dict() if not hourly.empty else {}
    for scenario, _label, wind_cap, solar_cap in _scenario_specs(
        wind_installed_mw,
        solar_installed_mw,
        split_wind_shares=config.split_wind_shares,
        include_eia860_operable=config.include_eia860_operable,
        installed_scenario_name=installed_scenario_name(config.generator_set, ba),
    ):
        total = float(wind_cap + solar_cap)
        rows.append(
            {
                "ba": ba,
                "analysis_period": analysis_period(config, years),
                "source_bundle": config.source_bundle,
                "start_year": int(years[0]),
                "end_year": int(years[-1]),
                "wind_loss_pct": _loss_pct_for(config, ba, "wind"),
                "solar_loss_pct": _loss_pct_for(config, ba, "solar"),
                "scenario": scenario,
                "wind_installed_mw": float(wind_cap),
                "solar_installed_mw": float(solar_cap),
                "total_renew_installed_mw": total,
                "wind_share": float(wind_cap / total) if total > 0 else np.nan,
                "solar_share": float(solar_cap / total) if total > 0 else np.nan,
                "resource_mix": _resource_mix(wind_cap, solar_cap),
                "rows_written": int(counts.get(scenario, 0)),
                "output_path": str(output_path),
            }
        )
    return rows


def _scenario_specs(
    wind_installed_mw: float,
    solar_installed_mw: float,
    *,
    split_wind_shares: tuple[float, ...],
    include_eia860_operable: bool,
    installed_scenario_name: str,
) -> list[tuple[str, str, float, float]]:
    wind_actual = float(wind_installed_mw)
    solar_actual = float(solar_installed_mw)
    total_actual = wind_actual + solar_actual
    scenarios: list[tuple[str, str, float, float]] = []
    if include_eia860_operable:
        scenarios.append((installed_scenario_name, "EIA-860 operable", wind_actual, solar_actual))
    if total_actual > 0:
        if wind_actual > 0 and solar_actual > 0:
            shares = split_wind_shares
        elif wind_actual > 0:
            shares = (1.0,)
        else:
            shares = (0.0,)
        for wind_share in shares:
            wind_cap = total_actual * float(wind_share)
            solar_cap = total_actual - wind_cap
            scenario = (
                _split_scenario_name(float(wind_share)),
                _split_scenario_label(float(wind_share)),
                wind_cap,
                solar_cap,
            )
            if scenario[0] not in {existing[0] for existing in scenarios}:
                scenarios.append(scenario)
    return scenarios


def installed_scenario_name(generator_set: str, ba: str) -> str:
    """Return the canonical installed-capacity public scenario name."""

    parts = str(generator_set).split("_")
    if len(parts) < 3 or parts[0] != "eia860" or not parts[1].isdigit():
        raise ConfigError(
            "Installed-capacity scenarios require a generator_set like "
            f"'eia860_2024_operable', got {generator_set!r}."
        )
    eia_year = parts[1]
    return f"installed_{eia_year}"


def _collapse_period_capacity(
    capacities: list[CapacityResult],
    *,
    kind: str,
    config: NetLoadConfig,
    ba: str,
    years: tuple[int, ...],
) -> CapacityResult:
    if not capacities:
        return CapacityResult(0.0, None, "")
    values = np.asarray([result.capacity_mw for result in capacities], dtype=float)
    if np.isnan(values).any():
        paths = "|".join(sorted({str(result.path or result.source) for result in capacities if result.path or result.source}))
        raise ValueError(
            f"{ba} {kind} installed capacity is NaN within {years[0]}-{years[-1]}. "
            f"Check capacity metadata sources: {paths or 'none'}."
        )
    delta = float(np.nanmax(values) - np.nanmin(values))
    if delta > config.capacity_tolerance_mw:
        raise ValueError(
            f"{ba} {kind} installed capacity changes within {years[0]}-{years[-1]}: "
            f"min={np.nanmin(values):.6f} MW max={np.nanmax(values):.6f} MW."
        )
    paths = "|".join(sorted({str(result.path or result.source) for result in capacities if result.path or result.source}))
    return CapacityResult(float(values[0]), capacities[0].path, paths)


def _period_case_paths(config: NetLoadConfig, years: tuple[int, ...]) -> dict[str, Path]:
    output_dir = _period_output_dir(config, years)
    source_label = _filename_source_label(config, years)
    period = f"{int(years[0])}_{int(years[-1])}"
    return {
        "output_dir": output_dir,
        "build_manifest_path": output_dir / f"scenario_metrics_build_manifest_{source_label}_{period}.csv",
        "scenario_manifest_path": output_dir / f"scenario_manifest_{source_label}_{period}.csv",
    }


def _period_output_path(config: NetLoadConfig, ba: str, years: tuple[int, ...]) -> Path:
    source_label = _filename_source_label(config, years)
    period = f"{int(years[0])}_{int(years[-1])}"
    return _period_output_dir(config, years) / f"{_period_output_file_ba(ba)}_{source_label}_{period}_scenario_metrics.csv"


def _period_output_file_ba(ba: str) -> str:
    if ba == "MISO_SUBREGION_SUM":
        return "MISO_SUM"
    return safe_slug(ba)


def _period_output_dir(config: NetLoadConfig, years: tuple[int, ...]) -> Path:
    return config.output_root / _period_source_parent(config, years) / config.generator_set / renewable_model_case(config)


def _period_source_parent(config: NetLoadConfig, years: tuple[int, ...]) -> Path:
    windows = _period_windows(config, years)
    if _single_sup3rcc_window(windows):
        window = windows[0]
        return source_tree_parent("sup3rcc", int(years[0]), climate_model=window.climate_model)
    return Path("mixed") / safe_slug(config.source_bundle)


def _filename_source_label(config: NetLoadConfig, years: tuple[int, ...]) -> str:
    windows = _period_windows(config, years)
    if _single_sup3rcc_window(windows):
        window = windows[0]
        label = source_model_slug("sup3rcc", window.climate_model, source_label=window.source_label)
        return label if label.startswith("sup3rcc_") else f"sup3rcc_{label}"
    return safe_slug(config.source_bundle)


def _period_windows(config: NetLoadConfig, years: tuple[int, ...]) -> tuple[NetLoadSourceWindow, ...]:
    seen: list[NetLoadSourceWindow] = []
    for year in years:
        window = source_window_for_year(config, year)
        if window not in seen:
            seen.append(window)
    return tuple(seen)


def _all_sup3rcc_windows(windows: tuple[NetLoadSourceWindow, ...]) -> bool:
    if not windows:
        return False
    return all(
        window.load_source.startswith("sup3rcc")
        and window.wind_source.startswith("sup3rcc")
        and window.solar_source.startswith("sup3rcc")
        for window in windows
    )


def _single_sup3rcc_window(windows: tuple[NetLoadSourceWindow, ...]) -> bool:
    return len(windows) == 1 and _all_sup3rcc_windows(windows)


def _source_window_summary(config: NetLoadConfig, years: tuple[int, ...], field: str) -> str:
    parts: list[str] = []
    for window in _period_windows(config, years):
        selected = [year for year in years if source_window_for_year(config, year) == window]
        if not selected:
            continue
        parts.append(f"{selected[0]}-{selected[-1]}:{getattr(window, field)}")
    return "|".join(parts)


def _period_metadata_value(config: NetLoadConfig, years: tuple[int, ...], field: str) -> str:
    values = []
    for window in _period_windows(config, years):
        value = getattr(window, field)
        if value not in (None, "") and value not in values:
            values.append(value)
    return "|".join(str(value) for value in values)


def _loss_multiplier(config: NetLoadConfig, kind: str, *, ba: str) -> float:
    loss_pct = _loss_pct_for(config, ba, kind)
    return 1.0 - float(loss_pct) / 100.0


def _loss_pct_for(config: NetLoadConfig, ba: str, kind: str) -> float:
    key = f"{kind}_loss_pct"
    if key not in {"wind_loss_pct", "solar_loss_pct"}:
        raise ConfigError(f"Unsupported renewable loss kind: {kind!r}.")
    losses = config.ba_losses.get(str(ba).strip().upper())
    if losses is not None:
        return float(losses[key])
    return float(config.wind_loss_pct if kind == "wind" else config.solar_loss_pct)


def _loss_case_label(config: NetLoadConfig, kind: str) -> str:
    key = f"{kind}_loss_pct"
    if config.ba_losses:
        values = {float(losses[key]) for losses in config.ba_losses.values()}
        values.add(float(config.wind_loss_pct if kind == "wind" else config.solar_loss_pct))
        return _loss_label(values.pop()) if len(values) == 1 else "ba_specific"
    return _loss_label(config.wind_loss_pct if kind == "wind" else config.solar_loss_pct)


def _loss_label(value: float) -> str:
    return f"{float(value):g}pct"


def _parse_loss_pct(value: object, *, field: str) -> float:
    try:
        loss = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field} must be numeric, got {value!r}.") from exc
    if not np.isfinite(loss) or loss < 0 or loss > 100:
        raise ConfigError(f"{field} must be between 0 and 100, got {value!r}.")
    return loss


def _parse_ba_losses(
    raw: object,
    *,
    global_wind_loss: float,
    global_solar_loss: float,
) -> dict[str, dict[str, float]]:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ConfigError("ba_losses must be a mapping from BA code to loss settings.")
    allowed = {"wind_loss_pct", "solar_loss_pct"}
    out: dict[str, dict[str, float]] = {}
    for ba, settings in raw.items():
        code = str(ba).strip().upper()
        if not code:
            raise ConfigError("ba_losses contains an empty BA code.")
        if not isinstance(settings, dict):
            raise ConfigError(f"ba_losses.{code} must be a mapping.")
        unknown = set(settings) - allowed
        if unknown:
            raise ConfigError(f"ba_losses.{code} has unsupported key(s): {', '.join(sorted(unknown))}.")
        out[code] = {
            "wind_loss_pct": _parse_loss_pct(
                settings.get("wind_loss_pct", global_wind_loss),
                field=f"ba_losses.{code}.wind_loss_pct",
            ),
            "solar_loss_pct": _parse_loss_pct(
                settings.get("solar_loss_pct", global_solar_loss),
                field=f"ba_losses.{code}.solar_loss_pct",
            ),
        }
    return out


def _parse_period_selection(data: dict[str, Any]) -> tuple[int, int, tuple[int, ...]]:
    if "start_year" in data or "end_year" in data:
        if "start_year" not in data or "end_year" not in data:
            raise ConfigError("net-load period must include both start_year and end_year.")
        start, end = int(data["start_year"]), int(data["end_year"])
        years = tuple(range(start, end + 1))
        if data.get("years") not in (None, ""):
            configured_years = _parse_year_selection(data.get("years"))
            if configured_years != years:
                raise ConfigError("net-load years must match start_year/end_year when both are provided.")
        return start, end, years
    years = _parse_year_selection(data.get("years"))
    return int(years[0]), int(years[-1]), years


def _parse_year_selection(raw: object) -> tuple[int, ...]:
    if isinstance(raw, dict):
        if "start" in raw and "end" in raw:
            start, end = int(raw["start"]), int(raw["end"])
            return tuple(range(start, end + 1))
        if "values" in raw:
            return tuple(int(value) for value in raw["values"])
    if isinstance(raw, list):
        if len(raw) == 2 and all(isinstance(value, int) for value in raw):
            return tuple(range(int(raw[0]), int(raw[1]) + 1))
        return tuple(int(value) for value in raw)
    raise ConfigError("net-load years must be {start, end}, {values}, or a list.")


def _derive_source_bundle(source_windows: tuple[NetLoadSourceWindow, ...], years: tuple[int, ...]) -> str:
    windows: list[NetLoadSourceWindow] = []
    for year in years:
        matches = [window for window in source_windows if int(year) in window.years]
        if len(matches) != 1:
            continue
        if matches[0] not in windows:
            windows.append(matches[0])
    if _all_sup3rcc_windows(tuple(windows)) and len(windows) == 1:
        label = source_model_slug("sup3rcc", windows[0].climate_model, source_label=windows[0].source_label)
        return label if label.startswith("sup3rcc_") else f"sup3rcc_{label}"
    source_tokens: list[str] = []
    for window in windows:
        for value in (window.load_source, window.wind_source, window.solar_source):
            token = safe_slug(value)
            if token not in source_tokens:
                source_tokens.append(token)
    return "_".join(source_tokens) if source_tokens else "unknown"


def _parse_source_window(raw: object) -> NetLoadSourceWindow:
    if not isinstance(raw, dict):
        raise ConfigError("source_windows entries must be mappings.")
    years = _parse_window_years(raw.get("years"))
    return NetLoadSourceWindow(
        years=years,
        load_source=str(raw["load_source"]),
        wind_source=str(raw["wind_source"]),
        solar_source=str(raw["solar_source"]),
        wind_cf_dataset=str(raw["wind_cf_dataset"]),
        solar_cf_dataset=str(raw["solar_cf_dataset"]),
        climate_model=str(raw["climate_model"]) if raw.get("climate_model") else None,
        source_label=str(raw["source_label"]) if raw.get("source_label") else None,
    )


def _parse_window_years(raw: object) -> tuple[int, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("source window years must be a non-empty list.")
    if len(raw) == 2 and all(isinstance(value, int) for value in raw):
        return tuple(range(int(raw[0]), int(raw[1]) + 1))
    return tuple(int(value) for value in raw)


def _parse_ba_selection(raw: object, *, include_miso_sum: bool) -> tuple[str, ...]:
    settings = raw if isinstance(raw, dict) else {}
    include = settings.get("include", ["ALL_WITH_LOAD"])
    exclude = set(_code_tuple(settings.get("exclude", [])))
    bas: list[str] = []
    for token in _code_tuple(include):
        if token == "ALL_WITH_LOAD":
            bas.extend(DEFAULT_BAS_WITH_LOAD)
        elif token in {"ALL_RESOURCE_ONLY_RENEWABLE", "ALL_RESOURCE_ONLY_RENEWABLES"}:
            bas.extend(DEFAULT_RESOURCE_ONLY_RENEWABLE_BAS)
        elif token == "ALL":
            bas.extend(DEFAULT_BAS_WITH_LOAD)
            bas.extend(DEFAULT_RESOURCE_ONLY_RENEWABLE_BAS)
        else:
            bas.append(token)
    if include_miso_sum:
        bas.append("MISO_SUBREGION_SUM")
    out: list[str] = []
    seen: set[str] = set()
    for ba in bas:
        if ba in exclude or ba in seen:
            continue
        seen.add(ba)
        out.append(ba)
    return tuple(out)


def _code_tuple(raw: object) -> tuple[str, ...]:
    if raw in (None, ""):
        return tuple()
    if isinstance(raw, str):
        return tuple(part.strip().upper() for part in raw.split(",") if part.strip())
    if isinstance(raw, list):
        return tuple(str(part).strip().upper() for part in raw if str(part).strip())
    raise ConfigError("BA/code selections must be strings or lists.")


def _required_list(data: dict[str, Any], key: str) -> list[object]:
    raw = data.get(key)
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"{key} must be a non-empty list.")
    return raw


def _resolve_required_path(
    raw: object,
    base_dir: Path,
    *,
    local_data_root: Path | None,
    repo_root: Path,
    inputs_root: Path,
    default: Path,
) -> Path:
    if raw in (None, ""):
        return default
    path = resolve_path(
        str(raw),
        base_dir,
        local_data_root=local_data_root,
        repo_root=repo_root,
        inputs_root=inputs_root,
    )
    if path is None:
        return default
    return path


def _validate_source_windows_cover_years(config: NetLoadConfig) -> None:
    for year in config.years:
        source_window_for_year(config, year)


def _selected_years(config: NetLoadConfig, years: set[int] | None) -> tuple[int, ...]:
    selected = config.years if years is None else tuple(year for year in config.years if year in years)
    if not selected:
        raise ConfigError("No net-load years selected.")
    return selected


def _output_source_name(source: str, window: NetLoadSourceWindow) -> str:
    return source_model_slug(
        source,
        window.climate_model,
        source_label=window.source_label if source.startswith("sup3rcc") else None,
    )


def _regridded_source_name(source: str, window: NetLoadSourceWindow, *, kind: str) -> str:
    if source.startswith("sup3rcc"):
        resource_source = f"sup3rcc_{kind}" if source == "sup3rcc" else source
        return regridded_source_slug(resource_source, window.climate_model, source_label=window.source_label)
    return regridded_source_slug(source, window.climate_model, source_label=window.source_label)


def _miso_mapping_source_key(source: str, window: NetLoadSourceWindow, *, kind: str) -> str:
    if source.startswith("sup3rcc"):
        return _regridded_source_name(source, window, kind=kind)
    return regridded_source_slug(source, window.climate_model, source_label=window.source_label)


def _pick_column(frame: pd.DataFrame, candidates: tuple[str, ...], *, required: bool) -> str | None:
    lower_to_original = {column.lower(): column for column in frame.columns}
    for candidate in candidates:
        if candidate in frame.columns:
            return candidate
        match = lower_to_original.get(candidate.lower())
        if match:
            return match
    if required:
        raise ValueError(f"Missing required column. Tried: {', '.join(candidates)}")
    return None


def _decode_strings(values: np.ndarray) -> np.ndarray:
    return np.asarray([value.decode() if isinstance(value, bytes) else str(value) for value in values])


def _split_scenario_name(wind_share: float) -> str:
    wind_pct = int(round(float(wind_share) * 100))
    return f"split_w{wind_pct:02d}_s{100 - wind_pct:02d}"


def _split_scenario_label(wind_share: float) -> str:
    wind_pct = int(round(float(wind_share) * 100))
    return f"{wind_pct}% Wind / {100 - wind_pct}% Solar"


def _resource_mix(wind_mw: float, solar_mw: float) -> str:
    has_wind = float(wind_mw) > 0
    has_solar = float(solar_mw) > 0
    if has_wind and has_solar:
        return "mixed"
    if has_wind:
        return "wind_only"
    if has_solar:
        return "solar_only"
    return "none"
