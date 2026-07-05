"""Publication verification plots and parity checks for wxdata outputs.

This module is separate from the data-production pipeline. It reads wxdata CSVs
or reference CSVs and writes figures/tables for visual parity checks.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Any, Literal

import numpy as np
import pandas as pd

from wxdata.artifacts import load_output_path, weighted_cf_output_path
from wxdata.config import WxDataConfig
from wxdata.load import MISO_SUBREGION_COMPONENTS
from wxdata.sources import selections_for_year


InputSource = Literal["wxdata", "reference"]

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SEASON_ORDER = ["Winter", "Spring", "Summer", "Fall"]
COLORS = {"actual": "#111827", "wind": "#1d4ed8", "solar": "#d97706", "load": "#9a3412"}
HEXBIN_CMAPS = {"wind": "Blues", "solar": "YlOrBr", "load": "OrRd"}
TECHNOLOGIES = ("wind", "solar", "load")


# User-facing options for the plotting command.
@dataclass(frozen=True)
class PublicationVerificationOptions:
    """Configuration for reproducing the publication verification figure set."""

    project_root: Path
    output_dir: Path
    compare_dir: Path | None = None
    input_source: InputSource = "wxdata"
    display_label: str = "MISO"
    generation_ba_code: str = "MISO"
    load_ba_code: str = "MISO"
    eia_year: int = 2022
    focus_year: int = 2023
    renewable_validation_years: tuple[int, ...] = (2022, 2023)
    load_validation_years: tuple[int, ...] = (2019, 2020, 2021, 2022, 2023)
    wind_source: str = "bchrrr"
    solar_source: str = "nsrdb"
    load_model_tag: str = "bchrrr_nsrdb"
    window_start: str = "2022-01-01 00:00:00"
    window_end: str = "2022-01-31 23:59:59"
    window_title: str | None = None
    display_timezone: str = "America/Chicago"
    load_duration_year: int = 2023


@dataclass(frozen=True)
class PublicationVerificationResult:
    """Files written by the publication verification command."""

    output_dir: Path
    saved_files: tuple[Path, ...]
    manifest_path: Path
    parity_report_path: Path | None


@dataclass
class VerificationData:
    renewable_yearly: dict[str, dict[int, pd.DataFrame]]
    renewable_stitched: dict[str, pd.DataFrame | None]
    renewable_manifest_subset: pd.DataFrame
    load_yearly: dict[int, pd.DataFrame]
    source_rows: list[dict[str, object]]


def slug(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z]+", "_", str(text)).strip("_").lower()


def _relative_to(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _reference_renewable_root(options: PublicationVerificationOptions) -> Path:
    return options.project_root / f"eia860_{options.eia_year}_installed_generation_validation"


def _tell_output_root(options: PublicationVerificationOptions) -> Path:
    return options.project_root / "tell_data" / "output"


def _renewable_output_stem(
    options: PublicationVerificationOptions,
    ba_code: str,
    source_key: str,
    weather_year: int,
) -> str:
    return f"eia860_{options.eia_year}_{ba_code.lower()}_{source_key}_{weather_year}"


def _reference_renewable_combined_path(
    options: PublicationVerificationOptions,
    ba_code: str,
    source_key: str,
    weather_year: int,
) -> Path:
    stem = _renewable_output_stem(options, ba_code, source_key, weather_year)
    return _reference_renewable_root(options) / source_key / str(weather_year) / f"{stem}_actual_vs_modeled.csv"


def _reference_renewable_stitched_path(
    options: PublicationVerificationOptions,
    ba_code: str,
    source_key: str,
    years: tuple[int, ...],
) -> Path:
    stem = f"eia860_{options.eia_year}_{ba_code.lower()}_{source_key}_{min(years)}_{max(years)}"
    return _reference_renewable_root(options) / source_key / "stitched" / f"{stem}_actual_vs_modeled_window.csv"


def _reference_load_actual_path(options: PublicationVerificationOptions, ba_code: str) -> Path:
    root = _tell_output_root(options) / "compiled_inputs"
    return root / f"{ba_code.upper()}_hourly_load.csv"


def _reference_load_prediction_path(
    options: PublicationVerificationOptions,
    ba_code: str,
    year: int,
) -> Path:
    root = _tell_output_root(options) / "predictions" / str(year)
    return root / f"{ba_code.upper()}_{year}_mlp_output_{options.load_model_tag}.csv"


def _read_generation_comparison_csv(path: Path) -> pd.DataFrame:
    """Read legacy renewable actual-vs-modeled CSVs."""

    df = pd.read_csv(path, index_col=0)
    if df.empty:
        return pd.DataFrame(columns=["actual_mw", "modeled_mw"])
    time_index = pd.to_datetime(df.index, errors="coerce", utc=True)
    if time_index.isna().any():
        raise ValueError(f"Could not parse one or more timestamps in {path}.")
    df = df.copy()
    df.index = time_index
    for column in ["actual_mw", "modeled_mw"]:
        if column not in df.columns:
            raise KeyError(f"{path} is missing required column '{column}'.")
    df = df[["actual_mw", "modeled_mw"]].apply(pd.to_numeric, errors="coerce").dropna().sort_index()
    df.index.name = "Time_UTC"
    return df


def _read_load_actual_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    for column in ["Time_UTC", "Load"]:
        if column not in df.columns:
            raise KeyError(f"{path} is missing required column '{column}'.")
    df = df.copy()
    df["Time_UTC"] = pd.to_datetime(df["Time_UTC"], errors="coerce", utc=True)
    if df["Time_UTC"].isna().any():
        raise ValueError(f"{path} contains unparseable timestamps in Time_UTC.")
    df["Load"] = pd.to_numeric(df["Load"], errors="coerce")
    df = df.dropna(subset=["Time_UTC", "Load"]).sort_values("Time_UTC")
    out = df.set_index("Time_UTC")[["Load"]].rename(columns={"Load": "actual_mw"})
    out.index.name = "Time_UTC"
    return out


def _read_load_prediction_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    for column in ["Time_UTC", "Load"]:
        if column not in df.columns:
            raise KeyError(f"{path} is missing required column '{column}'.")
    df = df.copy()
    df["Time_UTC"] = pd.to_datetime(df["Time_UTC"], errors="coerce", utc=True)
    if df["Time_UTC"].isna().any():
        raise ValueError(f"{path} contains unparseable timestamps in Time_UTC.")
    df["Load"] = pd.to_numeric(df["Load"], errors="coerce")
    df = df.dropna(subset=["Time_UTC", "Load"]).sort_values("Time_UTC")
    out = df.set_index("Time_UTC")[["Load"]].rename(columns={"Load": "modeled_mw"})
    out.index.name = "Time_UTC"
    return out


def _read_wxdata_load_actual_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    for column in ["Time_UTC", "Load"]:
        if column not in df.columns:
            raise KeyError(f"{path} is missing required column '{column}'.")
    df = df.copy()
    df["Time_UTC"] = pd.to_datetime(df["Time_UTC"], errors="coerce", utc=True)
    if df["Time_UTC"].isna().any():
        raise ValueError(f"{path} contains unparseable timestamps in Time_UTC.")
    df["Load"] = pd.to_numeric(df["Load"], errors="coerce")
    df = df.dropna(subset=["Time_UTC", "Load"]).sort_values("Time_UTC")
    out = df.set_index("Time_UTC")[["Load"]].rename(columns={"Load": "actual_mw"})
    out.index.name = "Time_UTC"
    return out


def _read_wxdata_time_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "time_utc" not in df.columns:
        raise KeyError(f"{path} is missing required column 'time_utc'.")
    df = df.copy()
    df["time_utc"] = pd.to_datetime(df["time_utc"], errors="coerce", utc=True)
    if df["time_utc"].isna().any():
        raise ValueError(f"{path} contains unparseable timestamps in time_utc.")
    return df.sort_values("time_utc")


def _align_actual_and_modeled(actual: pd.DataFrame, modeled: pd.DataFrame) -> pd.DataFrame:
    combined = pd.concat([actual["actual_mw"], modeled["modeled_mw"]], axis=1).dropna().sort_index()
    if combined.empty:
        raise ValueError("No overlapping timestamps were found between selected actual and modeled series.")
    return combined


def _sum_component_frames(
    component_frames: dict[str, pd.DataFrame],
    value_column: str,
    output_column: str,
) -> pd.DataFrame:
    renamed_frames = [
        frame[[value_column]].rename(columns={value_column: component_code})
        for component_code, frame in component_frames.items()
    ]
    combined = pd.concat(renamed_frames, axis=1).sort_index()
    total = combined.sum(axis=1, min_count=len(renamed_frames)).dropna()
    out = total.to_frame(output_column)
    out.index.name = "Time_UTC"
    return out


def _load_component_codes(options: PublicationVerificationOptions) -> tuple[str, ...]:
    if options.load_ba_code.upper() == "MISO_TOTAL":
        return tuple(component["ba_code"] for component in MISO_SUBREGION_COMPONENTS)
    return (options.load_ba_code.upper(),)


def _wxdata_actual_path(config: WxDataConfig, ba_code: str, kind: str, year: int) -> Path:
    return config.paths["actuals"] / "eia930" / f"{ba_code.upper()}_{kind}_{year}.csv"


def _wxdata_load_actual_path(config: WxDataConfig, ba_code: str) -> Path:
    return config.paths["inputs_root"] / "load_actuals" / f"{ba_code.upper()}_hourly_load.csv"


def _read_wxdata_actual_generation(
    config: WxDataConfig,
    ba_code: str,
    technology: str,
    year: int,
) -> pd.DataFrame:
    """Read EIA-930 actual wind/solar output produced by wxdata."""

    path = _wxdata_actual_path(config, ba_code, technology, year)
    actual_column = f"{technology}_actual_mw"
    actual = _read_wxdata_time_csv(path)
    if actual_column not in actual.columns:
        raise KeyError(f"{path} is missing required column '{actual_column}'.")
    out = actual.set_index("time_utc")[[actual_column]].rename(
        columns={actual_column: "actual_mw"}
    )
    out.index.name = "Time_UTC"
    return out


def _renewable_component_configs(config: WxDataConfig) -> list[WxDataConfig]:
    from wxdata.load import miso_renewable_subregion_configs

    return miso_renewable_subregion_configs(config) or [config]


def _installed_capacity_mw(config: WxDataConfig, source: str, selection=None) -> float:
    from wxdata.site_weather import read_regridded_mapping

    mapping = read_regridded_mapping(config, source, selection)
    if len(mapping.nameplate_mw) == 0:
        return 0.0
    return float(np.nansum(mapping.nameplate_mw))


def _read_wxdata_weighted_cf_mw(
    config: WxDataConfig,
    technology: str,
    year: int,
) -> pd.DataFrame:
    """Read wxdata weighted CF and convert it to MW for verification only."""

    selection = _selection_for_year(config, year)
    source = selection.wind_source if technology == "wind" else selection.solar_source
    cf_column = f"{technology}_cf"
    mw_column = f"{technology}_mw"
    path = weighted_cf_output_path(config, selection, kind=technology)
    modeled = _read_wxdata_time_csv(path)
    if mw_column in modeled.columns:
        frame = modeled.set_index("time_utc")[[mw_column]].rename(
            columns={mw_column: "modeled_mw"}
        )
    elif cf_column in modeled.columns:
        capacity_mw = _installed_capacity_mw(config, source, selection)
        frame = modeled.set_index("time_utc")[[cf_column]].rename(
            columns={cf_column: "modeled_mw"}
        )
        frame["modeled_mw"] = pd.to_numeric(frame["modeled_mw"], errors="coerce") * capacity_mw
    else:
        raise KeyError(f"{path} is missing required column '{cf_column}' or '{mw_column}'.")
    frame.index.name = "Time_UTC"
    return frame


def _load_reference_manifest(options: PublicationVerificationOptions) -> pd.DataFrame:
    path = _reference_renewable_root(options) / f"eia860_{options.eia_year}_installed_generation_validation_manifest.csv"
    if not path.exists():
        return pd.DataFrame()
    manifest = pd.read_csv(path)
    if manifest.empty:
        return manifest
    manifest["ba_code"] = manifest["ba_code"].astype(str).str.upper()
    manifest["source_key"] = manifest["source_key"].astype(str).str.lower()
    manifest["weather_year_str"] = manifest["weather_year"].astype(str)
    sources = {options.wind_source, options.solar_source}
    return manifest[
        (manifest["ba_code"] == options.generation_ba_code.upper())
        & (manifest["source_key"].isin(sources))
    ].copy()


def _selection_for_year(config: WxDataConfig, year: int):
    selections = selections_for_year(config.source_windows, year)
    if not selections:
        raise ValueError(f"No source selection configured for {year}.")
    return selections[0]


def _load_reference_renewables(
    options: PublicationVerificationOptions,
    source_rows: list[dict[str, object]],
) -> dict[str, dict[int, pd.DataFrame]]:
    mapping = {"wind": options.wind_source, "solar": options.solar_source}
    out: dict[str, dict[int, pd.DataFrame]] = {"wind": {}, "solar": {}}
    for technology, source_key in mapping.items():
        for year in options.renewable_validation_years:
            path = _reference_renewable_combined_path(
                options,
                options.generation_ba_code,
                source_key,
                year,
            )
            frame = _read_generation_comparison_csv(path)
            out[technology][year] = frame
            source_rows.append(
                {
                    "category": "renewable",
                    "technology": technology,
                    "year": year,
                    "source": "reference",
                    "path": str(path),
                    "rows": len(frame),
                }
            )
    return out


def _load_wxdata_renewable(
    config: WxDataConfig,
    options: PublicationVerificationOptions,
    technology: str,
    year: int,
) -> pd.DataFrame:
    modeled_components = {
        component.region_code: _read_wxdata_weighted_cf_mw(component, technology, year)
        for component in _renewable_component_configs(config)
    }
    modeled = _sum_component_frames(modeled_components, "modeled_mw", "modeled_mw")
    actual = _read_wxdata_actual_generation(
        config,
        options.generation_ba_code,
        technology,
        year,
    )
    return _align_actual_and_modeled(actual, modeled)


def _load_renewables(
    config: WxDataConfig,
    options: PublicationVerificationOptions,
    source_rows: list[dict[str, object]],
) -> dict[str, dict[int, pd.DataFrame]]:
    """Load wind/solar verification frames from reference or wxdata outputs."""

    if options.input_source == "reference":
        return _load_reference_renewables(options, source_rows)

    out: dict[str, dict[int, pd.DataFrame]] = {"wind": {}, "solar": {}}
    for technology in ("wind", "solar"):
        for year in options.renewable_validation_years:
            frame = _load_wxdata_renewable(config, options, technology, year)
            component_paths = [
                weighted_cf_output_path(
                    component,
                    _selection_for_year(config, year),
                    kind=technology,
                )
                for component in _renewable_component_configs(config)
            ]
            out[technology][year] = frame
            source_rows.append(
                {
                    "category": "renewable",
                    "technology": technology,
                    "year": year,
                    "source": "wxdata",
                    "path": ";".join(str(path) for path in component_paths),
                    "rows": len(frame),
                }
            )
    return out


def _load_reference_load(
    options: PublicationVerificationOptions,
    source_rows: list[dict[str, object]],
) -> dict[int, pd.DataFrame]:
    component_codes = _load_component_codes(options)
    actual_components = {
        component_code: _read_load_actual_csv(_reference_load_actual_path(options, component_code))
        for component_code in component_codes
    }
    actual_full = _sum_component_frames(actual_components, "actual_mw", "actual_mw")
    out: dict[int, pd.DataFrame] = {}
    for year in options.load_validation_years:
        predicted_components = {
            component_code: _read_load_prediction_csv(
                _reference_load_prediction_path(options, component_code, year)
            )
            for component_code in component_codes
        }
        predicted = _sum_component_frames(predicted_components, "modeled_mw", "modeled_mw")
        actual_subset = actual_full[actual_full.index.year == year].copy()
        frame = _align_actual_and_modeled(actual_subset, predicted)
        out[year] = frame
        source_rows.append(
            {
                "category": "load",
                "technology": "load",
                "year": year,
                "source": "reference",
                "path": str(_tell_output_root(options) / "predictions" / str(year)),
                "rows": len(frame),
            }
        )
    return out


def _load_wxdata_load(
    config: WxDataConfig,
    options: PublicationVerificationOptions,
    year: int,
) -> pd.DataFrame:
    component_codes = _load_component_codes(options)
    actual_components = {
        component_code: _read_wxdata_load_actual_csv(_wxdata_load_actual_path(config, component_code))
        for component_code in component_codes
    }
    actual_full = _sum_component_frames(actual_components, "actual_mw", "actual_mw")
    selection = _selection_for_year(config, year)
    path = load_output_path(config, selection)
    modeled = _read_wxdata_time_csv(path)
    if "load_mw" not in modeled.columns:
        raise KeyError(f"{path} is missing required column 'load_mw'.")
    modeled = modeled.set_index("time_utc")[["load_mw"]].rename(columns={"load_mw": "modeled_mw"})
    actual_subset = actual_full[actual_full.index.year == year].copy()
    return _align_actual_and_modeled(actual_subset, modeled)


def _load_load(
    config: WxDataConfig,
    options: PublicationVerificationOptions,
    source_rows: list[dict[str, object]],
) -> dict[int, pd.DataFrame]:
    """Load hourly load verification frames."""

    if options.input_source == "reference":
        return _load_reference_load(options, source_rows)

    out: dict[int, pd.DataFrame] = {}
    for year in options.load_validation_years:
        frame = _load_wxdata_load(config, options, year)
        source = "wxdata"
        path = str(load_output_path(config, _selection_for_year(config, year)))
        out[year] = frame
        source_rows.append(
            {
                "category": "load",
                "technology": "load",
                "year": year,
                "source": source,
                "path": path,
                "rows": len(frame),
            }
        )
    return out


def _load_stitched_renewables(options: PublicationVerificationOptions) -> dict[str, pd.DataFrame | None]:
    stitched: dict[str, pd.DataFrame | None] = {}
    mapping = {"wind": options.wind_source, "solar": options.solar_source}
    for technology, source_key in mapping.items():
        path = _reference_renewable_stitched_path(
            options,
            options.generation_ba_code,
            source_key,
            options.renewable_validation_years,
        )
        stitched[technology] = _read_generation_comparison_csv(path) if path.exists() else None
    return stitched


def load_verification_data(
    config: WxDataConfig,
    options: PublicationVerificationOptions,
) -> VerificationData:
    """Collect every time series needed by the publication verification plots."""

    source_rows: list[dict[str, object]] = []
    renewable_yearly = _load_renewables(config, options, source_rows)
    load_yearly = _load_load(config, options, source_rows)
    if options.input_source == "reference":
        renewable_stitched = _load_stitched_renewables(options)
        renewable_manifest_subset = _load_reference_manifest(options)
    else:
        renewable_stitched = {"wind": None, "solar": None}
        renewable_manifest_subset = pd.DataFrame()
    return VerificationData(
        renewable_yearly=renewable_yearly,
        renewable_stitched=renewable_stitched,
        renewable_manifest_subset=renewable_manifest_subset,
        load_yearly=load_yearly,
        source_rows=source_rows,
    )


def clean_metric_arrays(actual: pd.Series, modeled: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    actual_arr = pd.to_numeric(actual, errors="coerce").to_numpy(dtype=float)
    modeled_arr = pd.to_numeric(modeled, errors="coerce").to_numpy(dtype=float)
    valid = np.isfinite(actual_arr) & np.isfinite(modeled_arr)
    return actual_arr[valid], modeled_arr[valid]


def compute_renewable_metrics(actual: pd.Series, modeled: pd.Series) -> dict[str, float | int]:
    actual_arr, modeled_arr = clean_metric_arrays(actual, modeled)
    if actual_arr.size == 0:
        return {"MBE_MW": np.nan, "nMBE_pct": np.nan, "RMSE_MW": np.nan, "nRMSE_pct": np.nan, "R2": np.nan, "n_obs": 0}
    residual = modeled_arr - actual_arr
    mbe = float(np.mean(residual))
    rmse = float(np.sqrt(np.mean(residual**2)))
    mean_actual = float(np.mean(actual_arr))
    n_mbe = float(100.0 * mbe / mean_actual) if mean_actual != 0 else np.nan
    n_rmse = float(100.0 * rmse / mean_actual) if mean_actual != 0 else np.nan
    ss_res = float(np.sum((actual_arr - modeled_arr) ** 2))
    ss_tot = float(np.sum((actual_arr - np.mean(actual_arr)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else np.nan
    return {"MBE_MW": mbe, "nMBE_pct": n_mbe, "RMSE_MW": rmse, "nRMSE_pct": n_rmse, "R2": r2, "n_obs": int(actual_arr.size)}


def compute_load_metrics(actual: pd.Series, modeled: pd.Series) -> dict[str, float | int]:
    actual_arr, modeled_arr = clean_metric_arrays(actual, modeled)
    if actual_arr.size == 0:
        return {"RMS_ABS": np.nan, "RMS_NORM": np.nan, "MAPE": np.nan, "R2": np.nan, "n_obs": 0}
    rms_abs = float(np.sqrt(np.mean((modeled_arr - actual_arr) ** 2)))
    mean_actual = float(np.mean(actual_arr))
    rms_norm = float(rms_abs / mean_actual) if mean_actual != 0 else np.nan
    nonzero = actual_arr != 0
    mape = float(np.mean(np.abs((actual_arr[nonzero] - modeled_arr[nonzero]) / actual_arr[nonzero]))) if np.any(nonzero) else np.nan
    ss_res = float(np.sum((actual_arr - modeled_arr) ** 2))
    ss_tot = float(np.sum((actual_arr - np.mean(actual_arr)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else np.nan
    return {"RMS_ABS": rms_abs, "RMS_NORM": rms_norm, "MAPE": mape, "R2": r2, "n_obs": int(actual_arr.size)}


def compute_bias_and_rmse_pct(actual: pd.Series, modeled: pd.Series) -> dict[str, float | int]:
    actual_arr, modeled_arr = clean_metric_arrays(actual, modeled)
    if actual_arr.size == 0:
        return {"bias_pct": np.nan, "rmse_pct": np.nan, "n_obs": 0}
    residual = modeled_arr - actual_arr
    mean_actual = float(np.mean(actual_arr))
    bias_pct = float(100.0 * np.mean(residual) / mean_actual) if mean_actual != 0 else np.nan
    rmse_pct = float(100.0 * np.sqrt(np.mean(residual**2)) / mean_actual) if mean_actual != 0 else np.nan
    return {"bias_pct": bias_pct, "rmse_pct": rmse_pct, "n_obs": int(actual_arr.size)}


def _metrics_tables(data: VerificationData, options: PublicationVerificationOptions) -> dict[str, pd.DataFrame]:
    """Build the CSV metric tables that accompany the plots."""

    renewable_rows = []
    for technology, frames in data.renewable_yearly.items():
        for year, frame in frames.items():
            renewable_rows.append(
                {
                    "technology": technology,
                    "period": str(year),
                    **compute_renewable_metrics(frame["actual_mw"], frame["modeled_mw"]),
                }
            )
        stitched_frame = data.renewable_stitched.get(technology)
        if stitched_frame is not None:
            renewable_rows.append(
                {
                    "technology": technology,
                    "period": "stitched",
                    **compute_renewable_metrics(stitched_frame["actual_mw"], stitched_frame["modeled_mw"]),
                }
            )
    renewable_metrics = pd.DataFrame(renewable_rows).sort_values(["technology", "period"]).reset_index(drop=True)

    load_rows = [
        {
            "technology": "load",
            "period": str(year),
            **compute_load_metrics(frame["actual_mw"], frame["modeled_mw"]),
        }
        for year, frame in data.load_yearly.items()
    ]
    combined_load = pd.concat(list(data.load_yearly.values()), axis=0).sort_index()
    load_rows.append(
        {
            "technology": "load",
            "period": "all_years",
            **compute_load_metrics(combined_load["actual_mw"], combined_load["modeled_mw"]),
        }
    )
    load_metrics = pd.DataFrame(load_rows).sort_values(["technology", "period"]).reset_index(drop=True)

    focus = options.focus_year
    paper_summary = pd.DataFrame(
        [
            {
                "technology": "wind",
                "period": str(focus),
                **compute_renewable_metrics(
                    data.renewable_yearly["wind"][focus]["actual_mw"],
                    data.renewable_yearly["wind"][focus]["modeled_mw"],
                ),
            },
            {
                "technology": "solar",
                "period": str(focus),
                **compute_renewable_metrics(
                    data.renewable_yearly["solar"][focus]["actual_mw"],
                    data.renewable_yearly["solar"][focus]["modeled_mw"],
                ),
            },
            {
                "technology": "load",
                "period": str(focus),
                **compute_load_metrics(
                    data.load_yearly[focus]["actual_mw"],
                    data.load_yearly[focus]["modeled_mw"],
                ),
            },
        ]
    )
    return {
        "renewable_metrics_summary.csv": renewable_metrics,
        "load_metrics_summary.csv": load_metrics,
        "paper_focus_year_metrics_summary.csv": paper_summary,
    }


def _to_display_timezone(frame: pd.DataFrame, timezone: str) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    out = frame.copy()
    if out.index.tz is None:
        out.index = out.index.tz_localize("UTC").tz_convert(timezone)
    else:
        out.index = out.index.tz_convert(timezone)
    return out


def _local_window_bound(value: str, timezone: str) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize(timezone) if ts.tzinfo is None else ts.tz_convert(timezone)


def _filter_display_window(
    frame: pd.DataFrame,
    start: str,
    end: str,
    timezone: str,
) -> pd.DataFrame:
    display_frame = _to_display_timezone(frame, timezone)
    start_ts = _local_window_bound(start, timezone)
    end_ts = _local_window_bound(end, timezone)
    filtered = display_frame.loc[(display_frame.index >= start_ts) & (display_frame.index <= end_ts)].copy()
    if filtered.empty:
        raise ValueError(f"No data fall inside the requested window {start_ts} to {end_ts}.")
    return filtered


def _season_from_month(month: int) -> str:
    if month in (12, 1, 2):
        return "Winter"
    if month in (3, 4, 5):
        return "Spring"
    if month in (6, 7, 8):
        return "Summer"
    return "Fall"


def _technology_label(technology: str) -> str:
    return {"wind": "Wind", "solar": "Solar", "load": "Load"}[technology]


def _modeled_label(technology: str) -> str:
    return {"wind": "Modeled wind", "solar": "Modeled solar", "load": "Modeled load"}[technology]


def _technology_color(technology: str) -> str:
    return COLORS[technology]


def _annotation_text(technology: str, metrics: dict[str, float | int]) -> str:
    if technology in {"wind", "solar"}:
        return (
            f"nMBE = {float(metrics['nMBE_pct']):.1f}%\n"
            f"nRMSE = {float(metrics['nRMSE_pct']):.1f}%\n"
            f"R2 = {float(metrics['R2']):.3f}"
        )
    return (
        f"RMS_NORM = {float(metrics['RMS_NORM']):.3f}\n"
        f"MAPE = {100.0 * float(metrics['MAPE']):.1f}%\n"
        f"R2 = {float(metrics['R2']):.3f}"
    )


def _annotate_panel(ax: Any, technology: str, metrics: dict[str, float | int]) -> None:
    ax.text(
        0.02,
        0.98,
        _annotation_text(technology, metrics),
        transform=ax.transAxes,
        ha="left",
        va="top",
        fontsize=8.5,
        bbox={"boxstyle": "round,pad=0.25", "facecolor": "white", "edgecolor": "#d1d5db", "alpha": 0.95},
    )


def _add_one_to_one(ax: Any, x: pd.Series, y: pd.Series) -> None:
    low = float(min(x.min(), y.min()))
    high = float(max(x.max(), y.max()))
    ax.plot([low, high], [low, high], linestyle="--", linewidth=1.0, color="#6b7280", zorder=2)


def _monthly_metric_frame(frame: pd.DataFrame, timezone: str) -> pd.DataFrame:
    display_frame = _to_display_timezone(frame, timezone)
    rows = []
    for month, subset in display_frame.groupby(display_frame.index.month):
        rows.append({"month": int(month), **compute_bias_and_rmse_pct(subset["actual_mw"], subset["modeled_mw"])})
    return pd.DataFrame(rows).sort_values("month").reset_index(drop=True)


def _seasonal_diurnal_frame(frame: pd.DataFrame, timezone: str) -> pd.DataFrame:
    display_frame = _to_display_timezone(frame, timezone).copy()
    display_frame["season"] = [_season_from_month(ts.month) for ts in display_frame.index]
    display_frame["hour"] = display_frame.index.hour
    return display_frame.groupby(["season", "hour"])[["actual_mw", "modeled_mw"]].mean().reset_index()


def _configure_matplotlib() -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "figure.dpi": 140,
            "savefig.dpi": 300,
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.labelsize": 10,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.edgecolor": "#374151",
            "axes.linewidth": 0.8,
            "axes.facecolor": "white",
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
            "grid.color": "#d1d5db",
            "grid.linewidth": 0.7,
            "grid.alpha": 0.55,
            "legend.frameon": False,
            "legend.fontsize": 9,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
        }
    )


class _Writer:
    def __init__(self, options: PublicationVerificationOptions):
        self.options = options
        self.saved: list[dict[str, str]] = []

    def table(self, df: pd.DataFrame, filename: str, *, index: bool = False) -> Path:
        path = self.options.output_dir / filename
        df.to_csv(path, index=index)
        self.saved.append({"kind": "table", "path": str(path)})
        return path

    def figure(self, fig: Any, filename: str) -> Path:
        path = self.options.output_dir / filename
        fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
        self.saved.append({"kind": "figure", "path": str(path)})
        return path

    def manifest(self) -> Path:
        manifest = pd.DataFrame(self.saved)
        if manifest.empty:
            manifest = pd.DataFrame(columns=["kind", "path"])
        manifest["relative_path"] = [
            _relative_to(Path(path), self.options.project_root)
            for path in manifest["path"]
        ]
        path = self.options.output_dir / "output_manifest.csv"
        manifest.to_csv(path, index=False)
        self.saved.append({"kind": "table", "path": str(path)})
        return path


def write_publication_verification(
    config: WxDataConfig,
    options: PublicationVerificationOptions,
) -> PublicationVerificationResult:
    """Recreate the publication verification figure set and optional parity report."""

    _configure_matplotlib()
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    options.output_dir.mkdir(parents=True, exist_ok=True)
    data = load_verification_data(config, options)
    tables = _metrics_tables(data, options)
    writer = _Writer(options)

    for filename in [
        "renewable_metrics_summary.csv",
        "load_metrics_summary.csv",
        "paper_focus_year_metrics_summary.csv",
    ]:
        writer.table(tables[filename], filename)

    source_df = pd.DataFrame(data.source_rows)
    source_df.to_csv(options.output_dir / "input_source_manifest.csv", index=False)

    renewable_window_sources = {
        technology: pd.concat([frame for _, frame in sorted(year_map.items())], axis=0).sort_index()
        for technology, year_map in data.renewable_yearly.items()
    }
    load_window_source = pd.concat([frame for _, frame in sorted(data.load_yearly.items())], axis=0).sort_index()
    window_frames = {
        "wind": _filter_display_window(
            renewable_window_sources["wind"],
            options.window_start,
            options.window_end,
            options.display_timezone,
        ),
        "solar": _filter_display_window(
            renewable_window_sources["solar"],
            options.window_start,
            options.window_end,
            options.display_timezone,
        ),
        "load": _filter_display_window(
            load_window_source,
            options.window_start,
            options.window_end,
            options.display_timezone,
        ),
    }
    window_start_display = _local_window_bound(options.window_start, options.display_timezone)
    window_end_display = _local_window_bound(options.window_end, options.display_timezone)
    window_label = f"{window_start_display.strftime('%Y-%m-%d')} to {window_end_display.strftime('%Y-%m-%d')}"
    window_slug = f"{window_start_display.strftime('%Y%m%d')}_{window_end_display.strftime('%Y%m%d')}"

    window_value_frames = []
    for technology in TECHNOLOGIES:
        window_value_frames.append(
            window_frames[technology][["actual_mw", "modeled_mw"]].rename(
                columns={
                    "actual_mw": f"{technology}_actual_mw",
                    "modeled_mw": f"{technology}_modeled_mw",
                }
            )
        )
    window_values = pd.concat(window_value_frames, axis=1).sort_index()
    window_values.insert(0, "time_local", [timestamp.isoformat() for timestamp in window_values.index])
    window_values.insert(0, "time_utc", [timestamp.tz_convert("UTC").isoformat() for timestamp in window_values.index])
    writer.table(
        window_values.reset_index(drop=True),
        f"{slug(options.display_label)}_{window_slug}_verification_window_data.csv",
    )

    fig, axes = plt.subplots(3, 1, figsize=(12.5, 9.2), sharex=True)
    for ax, technology in zip(axes, TECHNOLOGIES):
        frame = window_frames[technology]
        ax.plot(frame.index, frame["actual_mw"], color=COLORS["actual"], linewidth=1.2, label="Actual")
        ax.plot(frame.index, frame["modeled_mw"], color=_technology_color(technology), linewidth=1.2, label=_modeled_label(technology))
        ax.set_ylabel(f"{_technology_label(technology)} (MW)")
        ax.grid(True)
        ax.legend(loc="upper left", bbox_to_anchor=(0.0, 1.02), ncol=2, borderaxespad=0.0)
    axes[-1].set_xlabel(f"Local time ({options.display_timezone})")
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b %d", tz=window_start_display.tzinfo))
    title = options.window_title or f"{options.display_label}: actual vs modeled verification window ({window_label})"
    fig.suptitle(
        title,
        y=0.995,
        fontsize=13,
        fontweight="semibold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.985))
    writer.figure(fig, f"{slug(options.display_label)}_{window_slug}_verification_window_overlay.png")
    plt.close(fig)

    focus = options.focus_year
    focus_frames = {
        "wind": data.renewable_yearly["wind"][focus],
        "solar": data.renewable_yearly["solar"][focus],
        "load": data.load_yearly[focus],
    }
    focus_metrics = {
        "wind": compute_renewable_metrics(focus_frames["wind"]["actual_mw"], focus_frames["wind"]["modeled_mw"]),
        "solar": compute_renewable_metrics(focus_frames["solar"]["actual_mw"], focus_frames["solar"]["modeled_mw"]),
        "load": compute_load_metrics(focus_frames["load"]["actual_mw"], focus_frames["load"]["modeled_mw"]),
    }

    fig, axes = plt.subplots(1, 3, figsize=(15.0, 4.9))
    for ax, technology in zip(axes, TECHNOLOGIES):
        frame = focus_frames[technology]
        artist = ax.hexbin(
            frame["actual_mw"],
            frame["modeled_mw"],
            gridsize=55,
            mincnt=1,
            cmap=HEXBIN_CMAPS[technology],
            linewidths=0,
        )
        colorbar = fig.colorbar(artist, ax=ax, fraction=0.046, pad=0.04)
        colorbar.set_label("Hours")
        _add_one_to_one(ax, frame["actual_mw"], frame["modeled_mw"])
        ax.set_title(_technology_label(technology), loc="left")
        ax.set_xlabel("Actual (MW)")
        ax.set_ylabel("Modeled (MW)" if technology in {"wind", "solar"} else "Predicted (MW)")
        ax.grid(True)
        _annotate_panel(ax, technology, focus_metrics[technology])
    fig.suptitle(
        f"{options.display_label}: annual verification agreement ({focus})",
        y=1.02,
        fontsize=13,
        fontweight="semibold",
    )
    fig.tight_layout()
    writer.figure(fig, f"{slug(options.display_label)}_{focus}_annual_agreement_hexbin.png")
    plt.close(fig)

    monthly_frames = {
        "wind": _monthly_metric_frame(data.renewable_yearly["wind"][focus], options.display_timezone),
        "solar": _monthly_metric_frame(data.renewable_yearly["solar"][focus], options.display_timezone),
        "load": _monthly_metric_frame(data.load_yearly[focus], options.display_timezone),
    }
    fig, axes = plt.subplots(2, 3, figsize=(14.8, 6.4), sharex=True)
    for col_index, technology in enumerate(TECHNOLOGIES):
        month_df = monthly_frames[technology]
        axes[0, col_index].plot(month_df["month"], month_df["bias_pct"], color=_technology_color(technology), marker="o", linewidth=1.3)
        axes[1, col_index].plot(month_df["month"], month_df["rmse_pct"], color=_technology_color(technology), marker="o", linewidth=1.3)
        axes[0, col_index].axhline(0.0, color="#9ca3af", linewidth=0.9, linestyle="--")
        axes[0, col_index].set_title(_technology_label(technology), loc="left")
        axes[0, col_index].grid(True)
        axes[1, col_index].grid(True)
        axes[1, col_index].set_xticks(range(1, 13))
        axes[1, col_index].set_xticklabels(MONTH_LABELS)
    axes[0, 0].set_ylabel("Bias (%)")
    axes[1, 0].set_ylabel("RMSE (%)")
    for ax in axes[1, :]:
        ax.set_xlabel("Month")
    fig.suptitle(
        f"{options.display_label}: monthly normalized error summary ({focus})",
        y=0.995,
        fontsize=13,
        fontweight="semibold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    writer.figure(fig, f"{slug(options.display_label)}_{focus}_monthly_error_summary.png")
    plt.close(fig)

    diurnal_frames = {
        "wind": _seasonal_diurnal_frame(data.renewable_yearly["wind"][focus], options.display_timezone),
        "solar": _seasonal_diurnal_frame(data.renewable_yearly["solar"][focus], options.display_timezone),
        "load": _seasonal_diurnal_frame(data.load_yearly[focus], options.display_timezone),
    }
    fig, axes = plt.subplots(3, 4, figsize=(15.4, 9.0), sharex=True)
    for row_index, technology in enumerate(TECHNOLOGIES):
        profile_df = diurnal_frames[technology]
        for col_index, season in enumerate(SEASON_ORDER):
            ax = axes[row_index, col_index]
            subset = profile_df[profile_df["season"] == season]
            ax.plot(subset["hour"], subset["actual_mw"], color=COLORS["actual"], linewidth=1.1, label="Actual")
            ax.plot(subset["hour"], subset["modeled_mw"], color=_technology_color(technology), linewidth=1.1, label=_modeled_label(technology))
            if row_index == 0:
                ax.set_title(season)
            if col_index == 0:
                ax.set_ylabel(f"{_technology_label(technology)} (MW)")
            if row_index == 2:
                ax.set_xlabel("Hour of day")
            ax.set_xlim(0, 23)
            ax.set_xticks([0, 6, 12, 18, 23])
            ax.grid(True)
    axes[0, 0].legend(loc="upper left")
    fig.suptitle(
        f"{options.display_label}: seasonal diurnal verification profiles ({focus}, {options.display_timezone})",
        y=0.995,
        fontsize=13,
        fontweight="semibold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    writer.figure(fig, f"{slug(options.display_label)}_{focus}_seasonal_diurnal_profiles.png")
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(15.0, 4.8))
    for ax, technology in zip(axes, TECHNOLOGIES):
        frame = focus_frames[technology]
        actual_sorted = np.sort(frame["actual_mw"].to_numpy(dtype=float))[::-1]
        modeled_sorted = np.sort(frame["modeled_mw"].to_numpy(dtype=float))[::-1]
        ax.plot(actual_sorted, color=COLORS["actual"], linewidth=1.2, label="Actual")
        ax.plot(modeled_sorted, color=_technology_color(technology), linewidth=1.2, label=_modeled_label(technology))
        ax.set_title(_technology_label(technology), loc="left")
        ax.set_xlabel("Sorted hour")
        ax.set_ylabel("MW")
        ax.grid(True)
    axes[0].legend(loc="upper right")
    fig.suptitle(
        f"{options.display_label}: duration-curve verification ({focus})",
        y=1.02,
        fontsize=13,
        fontweight="semibold",
    )
    fig.tight_layout()
    writer.figure(fig, f"{slug(options.display_label)}_{focus}_duration_curve_comparison.png")
    plt.close(fig)

    load_duration_frame = data.load_yearly[options.load_duration_year].copy().sort_index()
    actual_hourly_load = load_duration_frame["actual_mw"].to_numpy(dtype=float)
    actual_load_sorted = np.sort(actual_hourly_load)[::-1]
    modeled_load_sorted = np.sort(load_duration_frame["modeled_mw"].to_numpy(dtype=float))[::-1]
    hourly_x_hours = np.arange(len(actual_hourly_load), dtype=float)
    duration_x_hours = np.arange(len(actual_load_sorted), dtype=float)
    fig, ax = plt.subplots(figsize=(10.8, 6.6))
    ax.plot(hourly_x_hours, actual_hourly_load, color="#8ec5ff", linewidth=0.7, alpha=0.75, label="Chronological actual hourly load", zorder=1)
    ax.plot(duration_x_hours, actual_load_sorted, color=COLORS["actual"], linewidth=3.0, label="Actual load duration curve", zorder=4)
    ax.plot(duration_x_hours, modeled_load_sorted, color=COLORS["load"], linewidth=3.0, linestyle="--", label="Predicted load duration curve", zorder=5)
    hour_axis_max = len(actual_hourly_load)
    tick_values = list(np.arange(0, hour_axis_max + 1, 1000, dtype=int))
    if tick_values[-1] != hour_axis_max:
        tick_values.append(hour_axis_max)
    ax.set_xlim(0.0, float(hour_axis_max))
    ax.set_xticks(tick_values)
    ax.set_xlabel("Hours")
    ax.set_ylabel("MW")
    ax.set_title(f"{options.display_label} Load Duration Curve ({options.load_duration_year})", loc="center", fontsize=16)
    ax.grid(True)
    ax.legend(loc="upper right", bbox_to_anchor=(0.995, 0.995), borderaxespad=0.0)
    fig.tight_layout()
    writer.figure(fig, f"{slug(options.display_label)}_{options.load_duration_year}_load_duration_with_hourly_overlay.png")
    plt.close(fig)

    if not data.renewable_manifest_subset.empty:
        coverage_columns = [
            "ba_code",
            "source_key",
            "tech",
            "weather_year",
            "cf_dataset",
            "combined_rows",
            "regridded_gid_count_2022",
            "matched_gid_count_after_backfill",
            "remaining_missing_2022_gid_count",
            "nameplate_mw_2022_total",
            "nameplate_mw_2022_matched",
            "backfilled_nameplate_mw",
        ]
        coverage_subset = data.renewable_manifest_subset[
            data.renewable_manifest_subset["weather_year_str"].isin([str(year) for year in options.renewable_validation_years])
        ][coverage_columns].copy().sort_values(["source_key", "weather_year"])
        writer.table(coverage_subset, "renewable_capacity_coverage_summary.csv")

    available_stitched = {
        technology: frame
        for technology, frame in data.renewable_stitched.items()
        if frame is not None and not frame.empty
    }
    if available_stitched:
        fig, axes = plt.subplots(len(available_stitched), 1, figsize=(12.5, 3.6 * len(available_stitched)), sharex=False)
        if len(available_stitched) == 1:
            axes = [axes]
        for ax, (technology, frame) in zip(axes, available_stitched.items()):
            display_frame = _to_display_timezone(frame, options.display_timezone)
            metrics = compute_renewable_metrics(frame["actual_mw"], frame["modeled_mw"])
            ax.plot(display_frame.index, display_frame["actual_mw"], color=COLORS["actual"], linewidth=1.2, label="Actual")
            ax.plot(display_frame.index, display_frame["modeled_mw"], color=_technology_color(technology), linewidth=1.2, label=_modeled_label(technology))
            ax.set_title(f"{_technology_label(technology)} stitched verification window", loc="left")
            ax.set_ylabel("MW")
            ax.grid(True)
            _annotate_panel(ax, technology, metrics)
        axes[0].legend(loc="upper right")
        axes[-1].set_xlabel(f"Local time ({options.display_timezone})")
        fig.suptitle(f"{options.display_label}: stitched renewable verification window", y=0.995, fontsize=13, fontweight="semibold")
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        writer.figure(fig, f"{slug(options.display_label)}_stitched_renewable_window_overlay.png")
        plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(15.0, 4.7))
    for ax, technology in zip(axes, TECHNOLOGIES):
        frame = focus_frames[technology]
        residual = frame["modeled_mw"] - frame["actual_mw"]
        ax.hist(residual.to_numpy(dtype=float), bins=50, color=_technology_color(technology), alpha=0.8)
        ax.axvline(0.0, color="#111827", linewidth=1.0, linestyle="--")
        ax.set_title(_technology_label(technology), loc="left")
        ax.set_xlabel("Residual (MW)")
        ax.set_ylabel("Count")
        ax.grid(True)
    fig.suptitle(f"{options.display_label}: residual distributions ({focus})", y=1.02, fontsize=13, fontweight="semibold")
    fig.tight_layout()
    writer.figure(fig, f"{slug(options.display_label)}_{focus}_residual_distributions.png")
    plt.close(fig)

    manifest_path = writer.manifest()
    parity_report_path = compare_output_directory(options.output_dir, options.compare_dir) if options.compare_dir else None
    return PublicationVerificationResult(
        output_dir=options.output_dir,
        saved_files=tuple(Path(row["path"]) for row in writer.saved),
        manifest_path=manifest_path,
        parity_report_path=parity_report_path,
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _compare_csv(candidate: Path, reference: Path) -> dict[str, object]:
    try:
        left = pd.read_csv(candidate)
        right = pd.read_csv(reference)
    except Exception as exc:
        return {"data_match": False, "detail": f"csv_read_error: {exc}"}
    if candidate.name == "output_manifest.csv":
        left_names = list(Path(path).name for path in left.get("path", []))
        right_names = list(Path(path).name for path in right.get("path", []))
        return {
            "data_match": left.get("kind", pd.Series(dtype=str)).tolist() == right.get("kind", pd.Series(dtype=str)).tolist()
            and left_names == right_names,
            "detail": "manifest compared by kind and filename",
        }
    if left.shape != right.shape:
        return {"data_match": False, "detail": f"shape {left.shape} != {right.shape}"}
    if list(left.columns) != list(right.columns):
        return {"data_match": False, "detail": "columns differ"}
    numeric_cols = [column for column in left.columns if pd.api.types.is_numeric_dtype(left[column])]
    max_abs_diff = 0.0
    for column in numeric_cols:
        diff = (pd.to_numeric(left[column], errors="coerce") - pd.to_numeric(right[column], errors="coerce")).abs().max()
        if pd.notna(diff):
            max_abs_diff = max(max_abs_diff, float(diff))
    non_numeric = [column for column in left.columns if column not in numeric_cols]
    text_match = all(left[column].astype(str).tolist() == right[column].astype(str).tolist() for column in non_numeric)
    data_match = text_match and max_abs_diff <= 1e-9
    return {"data_match": data_match, "max_abs_numeric_diff": max_abs_diff, "detail": ""}


def _compare_image(candidate: Path, reference: Path) -> dict[str, object]:
    try:
        from PIL import Image
    except ImportError:
        return {"data_match": None, "detail": "Pillow not installed; hash comparison only"}
    with Image.open(candidate) as left_image, Image.open(reference) as right_image:
        left = np.asarray(left_image.convert("RGBA"), dtype=np.int16)
        right = np.asarray(right_image.convert("RGBA"), dtype=np.int16)
    if left.shape != right.shape:
        return {"data_match": False, "detail": f"image shape {left.shape} != {right.shape}"}
    diff = np.abs(left - right)
    return {
        "data_match": bool(np.max(diff) == 0),
        "pixel_max_abs_diff": int(np.max(diff)),
        "pixel_mean_abs_diff": float(np.mean(diff)),
        "detail": "",
    }


def compare_output_directory(candidate_dir: Path, reference_dir: Path | None) -> Path | None:
    """Write a parity report comparing wxdata output files against a reference directory."""

    if reference_dir is None:
        return None
    rows: list[dict[str, object]] = []
    for candidate in sorted(path for path in candidate_dir.iterdir() if path.is_file()):
        if candidate.name in {"parity_report.csv", "input_source_manifest.csv"}:
            continue
        reference = reference_dir / candidate.name
        row: dict[str, object] = {
            "file": candidate.name,
            "candidate_path": str(candidate),
            "reference_path": str(reference),
            "reference_exists": reference.exists(),
            "candidate_sha256": _sha256(candidate),
            "reference_sha256": _sha256(reference) if reference.exists() else "",
            "byte_exact": False,
            "data_match": False,
            "max_abs_numeric_diff": "",
            "pixel_max_abs_diff": "",
            "pixel_mean_abs_diff": "",
            "detail": "",
        }
        if not reference.exists():
            row["detail"] = "missing reference"
            rows.append(row)
            continue
        row["byte_exact"] = row["candidate_sha256"] == row["reference_sha256"]
        if candidate.suffix.lower() == ".csv":
            row.update(_compare_csv(candidate, reference))
        elif candidate.suffix.lower() == ".png":
            row.update(_compare_image(candidate, reference))
        else:
            row["data_match"] = row["byte_exact"]
        rows.append(row)
    report = candidate_dir / "parity_report.csv"
    pd.DataFrame(rows).to_csv(report, index=False)
    return report
