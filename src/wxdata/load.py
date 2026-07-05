"""Load forecast adapter for TELL and fixture-backed validation modes."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from wxdata.artifacts import load_output_path, load_weather_path
from wxdata.config import WxDataConfig, resolve_config_path
from wxdata.eia import actuals_output_path
from wxdata.load_settings import (
    local_timezone_for_region,
    load_local_timezone,
    load_mode,
    load_settings,
    tell_training_years,
    tell_x_variables,
)
from wxdata.sources import SourceSelection, selections_for_year


LOAD_COLUMNS = ("time_utc", "load_mw")
CLEANED_LOAD_ACTUAL_COLUMNS = (
    "time_utc",
    "load_actual_mw_raw",
    "load_actual_mw_clean",
    "load_clean_flag",
    "load_flag_missing_nonpositive",
    "load_flag_same_hour_7d_median_outlier",
    "load_clean_reason",
)
DEFAULT_MLP_CANDIDATES = (
    {"mlp_hidden_layer_sizes": 150, "mlp_max_iter": 1500},
    {"mlp_hidden_layer_sizes": 300, "mlp_max_iter": 2000},
    {"mlp_hidden_layer_sizes": 600, "mlp_max_iter": 2500},
    {"mlp_hidden_layer_sizes": 1200, "mlp_max_iter": 3000},
    {"mlp_hidden_layer_sizes": 2000, "mlp_max_iter": 4000},
)

MISO_SUBREGION_COMPONENTS = (
    {"ba_code": "MISO_0001", "tell_region": "0001", "ba_weather_code": "MISO_0001"},
    {"ba_code": "MISO_0004", "tell_region": "0004", "ba_weather_code": "MISO_0004"},
    {"ba_code": "MISO_0006", "tell_region": "0006", "ba_weather_code": "MISO_0006"},
    {"ba_code": "MISO_0027", "tell_region": "0027", "ba_weather_code": "MISO_0027"},
    {"ba_code": "MISO_0035", "tell_region": "0035", "ba_weather_code": "MISO_0035"},
    {"ba_code": "MISO_8910", "tell_region": "8910", "ba_weather_code": "MISO_8910"},
)
MISO_RENEWABLE_COMPONENTS = (
    {"ba_code": "MISO_0001", "miso_lrz": ("LRZ1",)},
    {"ba_code": "MISO_0004", "miso_lrz": ("LRZ4",)},
    {"ba_code": "MISO_0006", "miso_lrz": ("LRZ6",)},
    {"ba_code": "MISO_0027", "miso_lrz": ("LRZ2", "LRZ7")},
    {"ba_code": "MISO_0035", "miso_lrz": ("LRZ3", "LRZ5")},
    {"ba_code": "MISO_8910", "miso_lrz": ("LRZ8", "LRZ9", "LRZ10")},
)
# MISO is special: wxdata can train total MISO directly and also train the six
# TELL subregions. Summing subregions is an analysis step, not a pipeline output.
# MISO renewables are similarly written for total MISO and each LRZ group.
LOAD_INTERPOLATE_MAX_HOURS = 2
LOAD_OUTLIER_SAME_HOUR_WINDOW_DAYS = 7
LOAD_OUTLIER_SAME_HOUR_MIN_PERIODS = 5
LOAD_OUTLIER_SAME_HOUR_DEVIATION_FRACTION = 0.4
ROLLING_SELECTION_SHORT_HISTORY_ERROR = "Not enough TELL history to build rolling validation windows."


def _normalize_time_column(frame: pd.DataFrame, source_column: str = "time_utc") -> pd.Series:
    return pd.to_datetime(frame[source_column], errors="coerce", utc=True).dt.strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def actual_passthrough(config: WxDataConfig, selection: SourceSelection) -> Path:
    """Use EIA load actuals as a validation-mode load series."""

    path = actuals_output_path(config, "load", selection.year)
    if not path.exists():
        raise FileNotFoundError(
            f"Missing load actuals for passthrough mode: {path}. "
            "Run `wxdata data download-actuals --execute` first."
        )
    frame = pd.read_csv(path)
    if "load_actual_mw" not in frame.columns:
        raise ValueError(f"{path} is missing load_actual_mw.")
    out = pd.DataFrame(
        {
            "time_utc": _normalize_time_column(frame),
            "load_mw": pd.to_numeric(frame["load_actual_mw"], errors="coerce"),
        }
    ).dropna(subset=["time_utc"])
    out_path = load_output_path(config, selection)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.loc[:, LOAD_COLUMNS].to_csv(out_path, index=False)
    return out_path


def _tell_region(config: WxDataConfig) -> str:
    settings = load_settings(config)
    return str(settings.get("tell_region") or settings.get("ba_code") or config.region_code).strip()


def _resolve_local_path(config: WxDataConfig, value: object) -> Path:
    return resolve_config_path(config, value)


def _compiled_inputs_root(config: WxDataConfig) -> Path:
    settings = load_settings(config)
    return _resolve_local_path(
        config,
        settings.get(
            "compiled_inputs_root",
            "{inputs_root}/load_actuals",
        ),
    )


def _read_compiled_load_actual(config: WxDataConfig) -> pd.DataFrame:
    settings = load_settings(config)
    raw_path = settings.get("load_actual_path")
    if raw_path:
        candidates = [_resolve_local_path(config, raw_path)]
    else:
        root = _compiled_inputs_root(config)
        ba_code = str(settings.get("ba_code") or config.region_code).strip()
        tell_region = _tell_region(config)
        candidates = [root / f"{ba_code}_hourly_load.csv"]
        if tell_region != ba_code:
            candidates.append(root / f"{tell_region}_hourly_load.csv")
    path = next((candidate for candidate in candidates if candidate.exists()), candidates[0])
    if not path.exists():
        tried = ", ".join(str(candidate) for candidate in candidates)
        raise FileNotFoundError(f"Missing compiled TELL load actuals. Tried: {tried}")
    frame = pd.read_csv(path)
    required = {"Time_UTC", "Load"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    return pd.DataFrame(
        {
            "time_utc": pd.to_datetime(frame["Time_UTC"], errors="coerce", utc=True).dt.strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "Load": pd.to_numeric(frame["Load"], errors="coerce"),
        }
    ).dropna(subset=["time_utc", "Load"])


def _read_load_actual(config: WxDataConfig, year: int) -> pd.DataFrame:
    if str(load_settings(config).get("actuals_source", "")).lower() == "compiled_inputs":
        return _read_compiled_load_actual(config)

    path = actuals_output_path(config, "load", year)
    if not path.exists():
        raise FileNotFoundError(f"Missing TELL training load actuals: {path}")
    frame = pd.read_csv(path)
    if "load_actual_mw" not in frame.columns:
        raise ValueError(f"{path} is missing load_actual_mw.")
    return pd.DataFrame(
        {
            "time_utc": _normalize_time_column(frame),
            "Load": pd.to_numeric(frame["load_actual_mw"], errors="coerce"),
        }
    )


def _true_run_lengths(mask: pd.Series) -> pd.Series:
    mask = mask.fillna(False).astype(bool)
    groups = mask.ne(mask.shift()).cumsum()
    run_sizes = mask.groupby(groups).transform("sum")
    return run_sizes.where(mask, 0).astype(int)


def _join_reason_flags(reason_flags: dict[str, pd.Series]) -> pd.Series:
    reason_df = pd.DataFrame(
        {name: flag.fillna(False).astype(bool) for name, flag in reason_flags.items()}
    )
    joined = []
    for _, row in reason_df.iterrows():
        parts = [name for name, is_true in row.items() if bool(is_true)]
        joined.append("|".join(parts))
    return pd.Series(joined, index=reason_df.index, dtype="object")


def _clean_load_history(load_df: pd.DataFrame, config: WxDataConfig) -> pd.DataFrame:
    """Apply the small load-cleaning rules before TELL training."""

    settings = load_settings(config)
    required = {"Time_UTC", "Load"}
    missing = sorted(required - set(load_df.columns))
    if missing:
        raise ValueError(
            "Load history is missing required columns: "
            + ", ".join(missing)
            + f". Actual columns: {', '.join(str(column) for column in load_df.columns)}"
        )
    if settings.get("clean_load_history") is False:
        cleaned = load_df.copy()
        cleaned["Time_UTC"] = pd.to_datetime(cleaned["Time_UTC"], utc=True)
        raw_load = pd.to_numeric(cleaned["Load"], errors="coerce").astype(float)
        cleaned["Load_Raw"] = raw_load
        cleaned["Load"] = raw_load
        cleaned["Load_Clean_Flag"] = False
        cleaned["Load_Flag_Missing_Nonpositive"] = False
        cleaned["Load_Flag_Same_Hour_7D_Median_Outlier"] = False
        cleaned["Load_Clean_Reason"] = ""
        return cleaned
    local_timezone = load_local_timezone(config)
    cleaned = load_df.copy()
    cleaned["Time_UTC"] = pd.to_datetime(cleaned["Time_UTC"], utc=True)
    cleaned = (
        cleaned.sort_values("Time_UTC")
        .drop_duplicates(subset=["Time_UTC"], keep="last")
        .reset_index(drop=True)
    )

    raw_load = pd.to_numeric(cleaned["Load"], errors="coerce").astype(float)
    cleaned["Load_Raw"] = raw_load

    valid_positive = raw_load.notna() & (raw_load > 0)
    invalid = raw_load.isna() | (raw_load <= 0)

    dt_local = cleaned["Time_UTC"].dt.tz_convert(local_timezone)
    positive_only = raw_load.where(valid_positive)
    same_hour_7d_median = pd.Series(np.nan, index=cleaned.index, dtype=float)
    for hour in range(24):
        hour_mask = dt_local.dt.hour == hour
        hour_series = positive_only.loc[hour_mask]
        if hour_series.empty:
            continue
        same_hour_7d_median.loc[hour_series.index] = hour_series.rolling(
            window=int(settings.get("load_outlier_same_hour_window_days", LOAD_OUTLIER_SAME_HOUR_WINDOW_DAYS)),
            center=True,
            min_periods=int(settings.get("load_outlier_same_hour_min_periods", LOAD_OUTLIER_SAME_HOUR_MIN_PERIODS)),
        ).median()

    same_hour_7d_median_outlier = (
        valid_positive
        & same_hour_7d_median.notna()
        & (
            (raw_load - same_hour_7d_median).abs()
            >= float(
                settings.get(
                    "load_outlier_same_hour_deviation_fraction",
                    LOAD_OUTLIER_SAME_HOUR_DEVIATION_FRACTION,
                )
            )
            * same_hour_7d_median.abs()
        )
    )

    reason_flags = {
        "missing_or_nonpositive": invalid,
        "same_hour_7d_median_outlier": same_hour_7d_median_outlier,
    }
    flagged = invalid | same_hour_7d_median_outlier

    cleaned["Load"] = raw_load.copy()
    cleaned.loc[flagged, "Load"] = np.nan
    cleaned["Load_Clean_Flag"] = flagged.astype(bool)
    cleaned["Load_Flag_Missing_Nonpositive"] = invalid.astype(bool)
    cleaned["Load_Flag_Same_Hour_7D_Median_Outlier"] = same_hour_7d_median_outlier.astype(bool)
    cleaned["Load_Clean_Reason"] = _join_reason_flags(reason_flags)
    return cleaned


def cleaned_load_actual_output_path(config: WxDataConfig, year: int) -> Path:
    """Return the cleaned EIA-930 load actual output path."""

    return config.paths["actuals"] / "eia930" / f"{config.region_code}_cleaned_load_{year}.csv"


def cleaned_load_actuals_manifest_path(config: WxDataConfig) -> Path:
    """Return the cleaned EIA-930 load actuals manifest path."""

    return config.paths["manifests"] / f"{config.region_code}_cleaned_load_actuals_manifest.csv"


def _raw_eia930_load_frame(config: WxDataConfig, year: int) -> tuple[pd.DataFrame, Path, int]:
    """Read one raw EIA-930 load actual CSV in the strict operational schema."""

    path = actuals_output_path(config, "load", year)
    if not path.exists():
        raise FileNotFoundError(
            f"Missing raw EIA-930 load actuals for {config.region_code} {year}: {path}. "
            "Run `wxdata data download-actuals --execute` first."
        )
    frame = pd.read_csv(path)
    required = {"time_utc", "load_actual_mw"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(
            f"{path} is missing required columns: {', '.join(missing)}. "
            f"Actual columns: {', '.join(str(column) for column in frame.columns)}"
        )
    time_utc = pd.to_datetime(frame["time_utc"], errors="coerce", utc=True)
    invalid_time_rows = int(time_utc.isna().sum())
    if invalid_time_rows:
        raise ValueError(f"{path} contains {invalid_time_rows} invalid time_utc row(s).")
    out = pd.DataFrame(
        {
            "Time_UTC": time_utc,
            "Load": pd.to_numeric(frame["load_actual_mw"], errors="coerce"),
        }
    ).sort_values("Time_UTC")
    if out["Time_UTC"].duplicated().any():
        duplicates = int(out["Time_UTC"].duplicated().sum())
        raise ValueError(f"{path} contains {duplicates} duplicate time_utc row(s).")

    expected_hours = pd.date_range(
        f"{year}-01-01 00:00:00",
        f"{year + 1}-01-01 00:00:00",
        freq="h",
        tz="UTC",
        inclusive="left",
    )
    observed_hours = pd.DatetimeIndex(out["Time_UTC"])
    missing_input_hours = len(expected_hours.difference(observed_hours))
    out = (
        out.set_index("Time_UTC")
        .reindex(expected_hours)
        .rename_axis("Time_UTC")
        .reset_index()
    )
    return out, path, missing_input_hours


def _cleaned_load_actual_frame(cleaned: pd.DataFrame) -> pd.DataFrame:
    """Format cleaned load history for a public cleaned-actuals CSV."""

    return pd.DataFrame(
        {
            "time_utc": pd.to_datetime(cleaned["Time_UTC"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "load_actual_mw_raw": cleaned["Load_Raw"],
            "load_actual_mw_clean": cleaned["Load"],
            "load_clean_flag": cleaned["Load_Clean_Flag"].astype(bool),
            "load_flag_missing_nonpositive": cleaned["Load_Flag_Missing_Nonpositive"].astype(bool),
            "load_flag_same_hour_7d_median_outlier": cleaned["Load_Flag_Same_Hour_7D_Median_Outlier"].astype(bool),
            "load_clean_reason": cleaned["Load_Clean_Reason"].fillna(""),
        }
    ).loc[:, CLEANED_LOAD_ACTUAL_COLUMNS]


def planned_clean_load_actuals(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the cleaned EIA-930 load actual CSVs that would be written."""

    selected_years = sorted(years if years is not None else set(config.target_years))
    rows: list[dict[str, object]] = []
    for year in selected_years:
        raw_path = actuals_output_path(config, "load", year)
        out_path = cleaned_load_actual_output_path(config, year)
        rows.append(
            {
                "label": f"{config.region_code} cleaned load actuals {year}",
                "region_code": config.region_code,
                "year": year,
                "kind": "load",
                "reads": str(raw_path),
                "writes": str(out_path),
                "input_csv": str(raw_path),
                "output_csv": str(out_path),
                "file_format": "csv",
                "expected_columns": CLEANED_LOAD_ACTUAL_COLUMNS,
                "action": "missing input" if not raw_path.exists() else "overwrite" if out_path.exists() else "create",
            }
        )
    return rows


def clean_load_actuals(config: WxDataConfig, *, years: set[int] | None = None) -> Path:
    """Clean raw EIA-930 load actuals and write per-year cleaned CSVs."""

    selected_years = sorted(years if years is not None else set(config.target_years))
    rows_by_year: dict[int, dict[str, object]] = {}
    raw_parts: list[pd.DataFrame] = []

    for year in selected_years:
        out_path = cleaned_load_actual_output_path(config, year)
        row: dict[str, object] = {
            "region_code": config.region_code,
            "year": year,
            "kind": "load",
            "status": "pending",
            "input_csv": str(actuals_output_path(config, "load", year)),
            "output_csv": str(out_path),
            "rows_read": 0,
            "rows_written": 0,
            "non_missing_raw_hours": 0,
            "missing_input_hours": 0,
            "clean_flag_rows": 0,
            "error": "",
        }
        try:
            raw_year, raw_path, missing_input_hours = _raw_eia930_load_frame(config, year)
            raw_year["source_year"] = year
            row["input_csv"] = str(raw_path)
            row["rows_read"] = len(raw_year)
            row["non_missing_raw_hours"] = int(raw_year["Load"].notna().sum())
            row["missing_input_hours"] = int(missing_input_hours)
            raw_parts.append(raw_year)
        except Exception as exc:
            row["status"] = "error"
            row["error"] = str(exc)
        rows_by_year[year] = row

    if raw_parts:
        raw_history = (
            pd.concat(raw_parts, ignore_index=True)
            .drop_duplicates(subset=["Time_UTC"], keep="last")
            .sort_values("Time_UTC")
            .reset_index(drop=True)
        )
        cleaned_history = _clean_load_history(raw_history[["Time_UTC", "Load"]], config)
        cleaned_history["source_year"] = cleaned_history["Time_UTC"].dt.year

        for year in selected_years:
            row = rows_by_year[year]
            if row["status"] == "error":
                continue
            year_cleaned = cleaned_history.loc[cleaned_history["source_year"].eq(year)].copy()
            out = _cleaned_load_actual_frame(year_cleaned)
            out_path = cleaned_load_actual_output_path(config, year)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out.to_csv(out_path, index=False)
            row["status"] = "ok"
            row["rows_written"] = len(out)
            row["clean_flag_rows"] = int(out["load_clean_flag"].sum())

    manifest = cleaned_load_actuals_manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    rows = [rows_by_year[year] for year in selected_years]
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Cleaned load actuals had {len(errors)} error(s). See {manifest}.")
    return manifest


def _align_load_to_weather(load_df: pd.DataFrame, weather_df: pd.DataFrame, config: WxDataConfig) -> pd.DataFrame:
    expected_hours = weather_df["Time_UTC"].drop_duplicates().sort_values()
    load_min = load_df["Time_UTC"].min()
    load_max = load_df["Time_UTC"].max()
    expected_hours = expected_hours[(expected_hours >= load_min) & (expected_hours <= load_max)]
    load_series = load_df.set_index("Time_UTC")["Load"].sort_index().reindex(expected_hours).astype(float)

    nan_mask = load_series.isna()
    max_hours = int(load_settings(config).get("load_interpolate_max_hours", LOAD_INTERPOLATE_MAX_HOURS))
    short_gap_mask = nan_mask & (_true_run_lengths(nan_mask) <= max_hours)
    interpolated = load_series.interpolate(method="time", limit_area="inside")
    load_series = load_series.where(~short_gap_mask, interpolated)

    return load_series.reset_index().rename(columns={"index": "Time_UTC"})


def _read_weather_for_year(config: WxDataConfig, selection: SourceSelection, year: int) -> pd.DataFrame:
    year_selection = replace(selection, year=year)
    path = load_weather_path(config, year_selection)
    if not path.exists():
        raise FileNotFoundError(f"Missing TELL weather forcing: {path}")
    frame = pd.read_csv(path)
    required = {
        "time_utc",
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    out = frame.copy()
    out["time_utc"] = _normalize_time_column(out)
    # Match the legacy TELL script: missing humidity stays missing, then selected
    # predictor rows are dropped before model fitting/prediction.
    for column in out.columns:
        if column != "time_utc":
            out[column] = pd.to_numeric(out[column], errors="coerce")
    columns = ["time_utc"] + [column for column in out.columns if column not in {"time_utc", "Time_UTC"}]
    return out[columns]


ROLLING_CONTEXT_FIELDS = (
    "load_weather_source",
    "forecast_case",
    "scenario",
    "climate_model",
    "source_label",
)


def _same_load_weather_context(left: SourceSelection, right: SourceSelection) -> bool:
    """Return whether two selections can share rolling load-weather history."""

    return all(getattr(left, field) == getattr(right, field) for field in ROLLING_CONTEXT_FIELDS)


def _previous_load_weather_context(
    config: WxDataConfig,
    selection: SourceSelection,
    year: int,
) -> SourceSelection | None:
    """Return previous-year context only when the load-weather identity matches."""

    target = replace(selection, year=year)
    previous_year = int(year) - 1
    for candidate in selections_for_year(config.source_windows, previous_year):
        if _same_load_weather_context(candidate, target):
            return candidate
    return None


def _load_weather_context_summary(
    context: SourceSelection | None,
) -> dict[str, object]:
    """Return small audit fields for the rolling weather warm start."""

    return {
        "rolling_context_used": context is not None,
        "rolling_context_year": "" if context is None else context.year,
        "rolling_context_load_weather_source": "" if context is None else context.load_weather_source,
    }


def _read_weather_feature_input(
    config: WxDataConfig,
    selection: SourceSelection,
    year: int,
) -> pd.DataFrame:
    """Read one year of BA weather in the native TELL feature layout."""

    weather = _read_weather_for_year(config, selection, year).copy()
    weather["Time_UTC"] = pd.to_datetime(weather["time_utc"], utc=True)
    columns = ["Time_UTC"] + [
        column for column in weather.columns if column not in {"time_utc", "Time_UTC"}
    ]
    return weather[columns]


def _add_calendar_features(frame: pd.DataFrame, local_timezone: str) -> pd.DataFrame:
    out = frame.copy()
    dt_local = pd.to_datetime(out["Time_UTC"], utc=True).dt.tz_convert(local_timezone)
    day_of_week = dt_local.dt.dayofweek.astype(float)
    out["IsSaturday"] = (day_of_week == 5.0).astype(int)
    out["IsSunday"] = (day_of_week == 6.0).astype(int)

    from pandas.tseries.holiday import USFederalHolidayCalendar

    holidays = USFederalHolidayCalendar().holidays(
        start=dt_local.min().normalize(),
        end=dt_local.max().normalize(),
    )
    out["IsHoliday"] = dt_local.dt.normalize().isin(holidays).astype(int)
    return out


def _add_engineered_features(frame: pd.DataFrame, config: WxDataConfig) -> pd.DataFrame:
    settings = load_settings(config)
    local_timezone = load_local_timezone(config)
    out = _add_calendar_features(frame, local_timezone)
    dt_local = pd.to_datetime(out["Time_UTC"], utc=True).dt.tz_convert(local_timezone)

    hour = dt_local.dt.hour.astype(float)
    day_of_year = dt_local.dt.dayofyear.astype(float)
    day_of_week = dt_local.dt.dayofweek.astype(float)

    out["Hour_sin"] = np.sin(2.0 * np.pi * hour / 24.0)
    out["Hour_cos"] = np.cos(2.0 * np.pi * hour / 24.0)
    out["DOY_sin"] = np.sin(2.0 * np.pi * day_of_year / 365.25)
    out["DOY_cos"] = np.cos(2.0 * np.pi * day_of_year / 365.25)
    out["DOW_sin"] = np.sin(2.0 * np.pi * day_of_week / 7.0)
    out["DOW_cos"] = np.cos(2.0 * np.pi * day_of_week / 7.0)
    out["temperature_2m_sq"] = out["temperature_2m"] ** 2
    out["CoolDegC"] = (out["temperature_2m"] - 18.0).clip(lower=0.0)
    out["HeatDegC"] = (18.0 - out["temperature_2m"]).clip(lower=0.0)
    out["temperature_2m_x_specifichumidity_2m"] = (
        out["temperature_2m"] * out["specifichumidity_2m"]
    )

    out = out.sort_values("Time_UTC").reset_index(drop=True)
    min_periods = int(settings.get("rolling_min_periods", 1))
    temperature_windows = settings.get("temperature_2m_roll_windows_h", [24, 72])
    humidity_windows = settings.get("specifichumidity_2m_roll_windows_h", [24, 72])
    temperature_lags = settings.get("temperature_2m_lag_windows_h", [24, 48])
    for window in temperature_windows:
        hours = int(window)
        out[f"temperature_2m_roll_mean_{hours}h"] = out["temperature_2m"].rolling(
            hours,
            min_periods=min_periods,
        ).mean()
    for window in humidity_windows:
        hours = int(window)
        out[f"specifichumidity_2m_roll_mean_{hours}h"] = out["specifichumidity_2m"].rolling(
            hours,
            min_periods=min_periods,
        ).mean()
    out["temperature_2m_delta_24h"] = out["temperature_2m"] - out["temperature_2m"].shift(24)
    for window in temperature_lags:
        hours = int(window)
        out[f"temperature_2m_lag_{hours}h"] = out["temperature_2m"].shift(hours)

    for variable in tell_x_variables(config):
        if variable in out.columns:
            out[variable] = pd.to_numeric(out[variable], errors="coerce")
    return out


def _tell_frame(config: WxDataConfig, selection: SourceSelection, year: int) -> pd.DataFrame:
    """Build one TELL-style table with actual load plus weather features."""

    settings = load_settings(config)
    population = float(settings.get("population", 1.0))
    load_actual = _read_load_actual(config, year).copy()
    load_actual["Time_UTC"] = pd.to_datetime(load_actual["time_utc"], utc=True)
    load_actual = _clean_load_history(load_actual[["Time_UTC", "Load"]], config)
    weather = _read_weather_for_year(config, selection, year).copy()
    weather["Time_UTC"] = pd.to_datetime(weather["time_utc"], utc=True)
    weather = weather[
        ["Time_UTC"] + [column for column in weather.columns if column not in {"time_utc", "Time_UTC"}]
    ]
    aligned_load = _align_load_to_weather(load_actual, weather[["Time_UTC"]], config)
    frame = aligned_load.merge(weather, on="Time_UTC", how="inner")
    frame = frame.dropna(subset=["Time_UTC", "Load", "temperature_2m", "windspeed_10m", "ghi"]).copy()
    stamp_utc = pd.to_datetime(frame["Time_UTC"], utc=True)
    stamp_local = stamp_utc.dt.tz_convert(load_local_timezone(config))
    frame["year"] = stamp_utc.dt.year
    frame["month"] = stamp_utc.dt.month
    frame["day"] = stamp_utc.dt.day
    frame["hour"] = stamp_utc.dt.hour
    frame["Year"] = stamp_local.dt.year
    frame["Month"] = stamp_local.dt.month
    frame["Day"] = stamp_local.dt.day
    frame["Hour"] = stamp_local.dt.hour
    frame["Time_UTC"] = stamp_utc.dt.strftime("%Y-%m-%d %H:%M:%S")
    frame["Population"] = population
    frame = _add_engineered_features(frame, config)
    columns = [
        "Time_UTC",
        "year",
        "month",
        "day",
        "hour",
        "Year",
        "Month",
        "Day",
        "Hour",
        "Load",
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
        "Population",
    ]
    for variable in tell_x_variables(config):
        if variable not in columns:
            columns.append(variable)
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"TELL input frame is missing columns: {', '.join(missing)}")
    return frame[columns]


def _tell_training_frame(
    config: WxDataConfig,
    selection: SourceSelection,
    years: list[int],
) -> pd.DataFrame:
    """Build the multi-year TELL training table."""

    settings = load_settings(config)
    population = float(settings.get("population", 1.0))
    load_actual = pd.concat([_read_load_actual(config, year) for year in years], ignore_index=True)
    load_actual["Time_UTC"] = pd.to_datetime(load_actual["time_utc"], utc=True)
    load_actual = (
        load_actual[["Time_UTC", "Load"]]
        .drop_duplicates(subset=["Time_UTC"], keep="last")
        .sort_values("Time_UTC")
        .reset_index(drop=True)
    )
    load_actual = _clean_load_history(load_actual, config)

    weather_frames = []
    context_selection = _previous_load_weather_context(config, selection, min(years))
    if context_selection is not None:
        weather_frames.append(
            _read_weather_feature_input(config, context_selection, context_selection.year)
        )
    for year in years:
        weather_frames.append(_read_weather_feature_input(config, selection, year))
    weather = (
        pd.concat(weather_frames, ignore_index=True)
        .drop_duplicates(subset=["Time_UTC"], keep="last")
        .sort_values("Time_UTC")
        .reset_index(drop=True)
    )
    for column in [column for column in weather.columns if column != "Time_UTC"]:
        weather[column] = pd.to_numeric(weather[column], errors="coerce")
    weather = _add_engineered_features(weather, config)

    aligned_load = _align_load_to_weather(load_actual, weather[["Time_UTC"]], config)
    frame = aligned_load.merge(weather, on="Time_UTC", how="inner")
    frame = frame.dropna(subset=["Time_UTC", "Load", "temperature_2m", "windspeed_10m", "ghi"]).copy()
    stamp_utc = pd.to_datetime(frame["Time_UTC"], utc=True)
    stamp_local = stamp_utc.dt.tz_convert(load_local_timezone(config))
    frame["year"] = stamp_utc.dt.year
    frame["month"] = stamp_utc.dt.month
    frame["day"] = stamp_utc.dt.day
    frame["hour"] = stamp_utc.dt.hour
    frame["Year"] = stamp_local.dt.year
    frame["Month"] = stamp_local.dt.month
    frame["Day"] = stamp_local.dt.day
    frame["Hour"] = stamp_local.dt.hour
    frame["Time_UTC"] = stamp_utc.dt.strftime("%Y-%m-%d %H:%M:%S")
    frame["Population"] = population
    columns = [
        "Time_UTC",
        "year",
        "month",
        "day",
        "hour",
        "Year",
        "Month",
        "Day",
        "Hour",
        "Load",
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
        "Population",
    ]
    for variable in tell_x_variables(config):
        if variable not in columns:
            columns.append(variable)
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"TELL training frame is missing columns: {', '.join(missing)}")
    return frame[columns]


def _training_selection(config: WxDataConfig, selection: SourceSelection) -> SourceSelection:
    """Return the weather source used to train TELL."""

    settings = load_settings(config)
    training_source = settings.get("training_weather_source")
    if not training_source:
        return selection
    training_source = str(training_source)
    training_climate_model = settings.get("training_climate_model")
    if training_climate_model in (None, ""):
        training_climate_model = (
            selection.climate_model if training_source.lower().startswith("sup3rcc") else None
        )
    training_source_label = settings.get("training_source_label")
    return replace(
        selection,
        load_weather_source=training_source,
        climate_model=str(training_climate_model) if training_climate_model else None,
        source_label=str(training_source_label) if training_source_label else None,
    )


def _training_weather_paths(config: WxDataConfig, selection: SourceSelection) -> tuple[str, ...]:
    """Return BA-weather CSVs needed to train one TELL model."""

    training = _training_selection(config, selection)
    paths = []
    training_years = [int(year) for year in tell_training_years(config)]
    if training_years:
        context_selection = _previous_load_weather_context(config, training, min(training_years))
        if context_selection is not None:
            paths.append(str(load_weather_path(config, context_selection)))
    for year in training_years:
        paths.append(str(load_weather_path(config, replace(training, year=year))))
    return tuple(dict.fromkeys(paths))


def _tell_prediction_frame(
    config: WxDataConfig,
    selection: SourceSelection,
    year: int,
    *,
    x_variables: list[str] | None = None,
) -> pd.DataFrame:
    """Build the target-year weather table that TELL predicts from."""

    settings = load_settings(config)
    predictors = x_variables or tell_x_variables(config)
    population = float(settings.get("population", 1.0))
    weather_frames = []
    context_selection = _previous_load_weather_context(config, selection, year)
    if context_selection is not None:
        weather_frames.append(
            _read_weather_feature_input(config, context_selection, context_selection.year)
        )
    weather_frames.append(_read_weather_feature_input(config, selection, year))
    frame = pd.concat(weather_frames, ignore_index=True)
    frame = frame[
        [
            "Time_UTC",
            "temperature_2m",
            "specifichumidity_2m",
            "windspeed_10m",
            "ghi",
            "relativehumidity_2m",
            "pressure_0m",
        ]
    ].dropna(
        subset=["Time_UTC", "temperature_2m", "specifichumidity_2m", "windspeed_10m", "ghi"]
    )
    stamp_utc = pd.to_datetime(frame["Time_UTC"], utc=True)
    stamp_local = stamp_utc.dt.tz_convert(load_local_timezone(config))
    frame["year"] = stamp_utc.dt.year
    frame["month"] = stamp_utc.dt.month
    frame["day"] = stamp_utc.dt.day
    frame["hour"] = stamp_utc.dt.hour
    frame["Year"] = stamp_local.dt.year
    frame["Month"] = stamp_local.dt.month
    frame["Day"] = stamp_local.dt.day
    frame["Hour"] = stamp_local.dt.hour
    frame["Time_UTC"] = stamp_utc.dt.strftime("%Y-%m-%d %H:%M:%S")
    frame["Population"] = population
    frame = _add_engineered_features(frame, config)
    frame = frame[pd.to_datetime(frame["Time_UTC"], utc=True).dt.year == int(year)].reset_index(drop=True)
    frame = frame.dropna(subset=[variable for variable in predictors if variable in frame.columns])
    columns = [
        "Time_UTC",
        "year",
        "month",
        "day",
        "hour",
        "Year",
        "Month",
        "Day",
        "Hour",
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
        "Population",
    ]
    for variable in predictors:
        if variable not in columns:
            columns.append(variable)
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"TELL prediction frame is missing columns: {', '.join(missing)}")
    return frame[columns]


def _tell_kwargs(config: WxDataConfig, selection: SourceSelection) -> dict[str, Any]:
    settings = load_settings(config)
    training_years = list(tell_training_years(config))
    if not training_years:
        raise ValueError("load.tell_training_years must include at least one year.")
    split_year = int(selection.year)
    split_datetime = pd.Timestamp(year=split_year, month=1, day=1) - pd.Timedelta(hours=1)
    kwargs: dict[str, Any] = {
        "x_variables": tell_x_variables(config),
        "y_variables": ["Load"],
        "add_dayofweek_xvars": bool(settings.get("add_dayofweek_xvars", False)),
        "start_time": str(settings.get("start_time", f"{min(training_years)}-01-01 00:00:00")),
        "end_time": str(
            settings.get("end_time", f"{max(max(training_years), split_year)}-12-31 23:00:00")
        ),
        "split_datetime": str(
            settings.get("split_datetime", split_datetime.strftime("%Y-%m-%d %H:%M:%S"))
        ),
        "seed_value": int(settings.get("seed_value", 391)),
        "verbose": bool(settings.get("verbose", False)),
    }
    for source_key, tell_key, caster in (
        ("mlp_hidden_layer_sizes", "mlp_hidden_layer_sizes", int),
        ("mlp_max_iter", "mlp_max_iter", int),
        ("mlp_validation_fraction", "mlp_validation_fraction", float),
    ):
        if source_key in settings and settings[source_key] is not None:
            kwargs[tell_key] = caster(settings[source_key])
    return kwargs


def _effective_x_variables(training: pd.DataFrame, x_variables: list[str]) -> list[str]:
    """Drop predictors that would create NaNs during TELL min-max scaling."""

    effective: list[str] = []
    dropped: list[str] = []
    for variable in x_variables:
        if variable not in training.columns:
            dropped.append(variable)
            continue
        values = pd.to_numeric(training[variable], errors="coerce")
        finite = values[np.isfinite(values)]
        if finite.empty or float(finite.max()) == float(finite.min()):
            dropped.append(variable)
            continue
        effective.append(variable)
    if not effective:
        raise ValueError("No non-constant finite TELL x_variables remain after screening.")
    if dropped:
        print(
            "Dropped constant/non-finite TELL predictors: " + ", ".join(dropped),
            flush=True,
        )
    return effective


def _rolling_validation_windows(training: pd.DataFrame, settings: dict[str, Any]) -> list[dict[str, pd.Timestamp]]:
    times = pd.to_datetime(training["Time_UTC"], utc=True).drop_duplicates().sort_values()
    start_time = settings.get("start_time")
    end_time = settings.get("end_time")
    if start_time:
        times = times[times >= pd.Timestamp(start_time, tz="UTC")]
    if end_time:
        times = times[times <= pd.Timestamp(end_time, tz="UTC")]
    if times.empty:
        raise ValueError("No TELL training timestamps are available for rolling validation.")

    holdout = pd.Timedelta(days=int(settings.get("train_holdout_days", 30)))
    step = pd.Timedelta(days=int(settings.get("rolling_validation_step_days", 90)))
    min_history = pd.Timedelta(days=int(settings.get("min_train_history_days", 365)))
    target_windows = int(settings.get("rolling_validation_windows", 4))
    train_start = times.min()
    train_end = times.max()
    windows: list[dict[str, pd.Timestamp]] = []
    offset = pd.Timedelta(0)
    while len(windows) < target_windows:
        end_ts = train_end - offset
        split_ts = end_ts - holdout
        if split_ts <= train_start + min_history:
            break
        windows.append({"train_start": train_start, "split_ts": split_ts, "end_ts": end_ts})
        offset += step
    windows = list(reversed(windows))
    if not windows:
        raise ValueError(ROLLING_SELECTION_SHORT_HISTORY_ERROR)
    return windows


def _configured_mlp_candidates(settings: dict[str, Any]) -> list[dict[str, int]]:
    raw = settings.get("mlp_candidates", DEFAULT_MLP_CANDIDATES)
    return [
        {
            "mlp_hidden_layer_sizes": int(candidate["mlp_hidden_layer_sizes"]),
            "mlp_max_iter": int(candidate["mlp_max_iter"]),
        }
        for candidate in raw
    ]


def _split_development_and_test_years(
    years: list[int],
    settings: dict[str, Any],
) -> tuple[list[int], list[int]]:
    """Match the PIE load script's development/final-test year split."""

    ordered = sorted(dict.fromkeys(int(year) for year in years))
    final_count = int(settings.get("final_test_year_count", 1))
    if final_count <= 0:
        return ordered, []
    if len(ordered) <= final_count:
        raise ValueError(
            f"Need more than final_test_year_count={final_count} TELL training years. "
            f"Got {ordered}."
        )
    return ordered[:-final_count], ordered[-final_count:]


def _model_training_frame(training: pd.DataFrame, settings: dict[str, Any]) -> pd.DataFrame:
    """Return the development window passed to TELL training."""

    out = training.copy()
    times = pd.to_datetime(out["Time_UTC"], utc=True)
    if settings.get("start_time"):
        times_start = pd.Timestamp(settings["start_time"], tz="UTC")
        out = out.loc[times >= times_start].copy()
        times = pd.to_datetime(out["Time_UTC"], utc=True)
    if settings.get("end_time"):
        times_end = pd.Timestamp(settings["end_time"], tz="UTC")
        out = out.loc[times <= times_end].copy()
    if out.empty:
        raise ValueError("No TELL training rows remain inside start_time/end_time.")
    return out


def _metric_value(stats: pd.DataFrame | None, metric: str) -> float:
    if stats is None or stats.empty:
        return np.nan
    row = stats.iloc[0]
    if metric in row:
        return float(row[metric])
    return np.nan


def _select_mlp_candidate(
    *,
    train_fn,
    config: WxDataConfig,
    training: pd.DataFrame,
    training_dir: Path,
    model_dir: Path,
    kwargs: dict[str, Any],
) -> dict[str, int]:
    settings = load_settings(config)
    region = _tell_region(config)
    metric = str(settings.get("model_selection_metric", "RMS_NORM"))
    windows = _rolling_validation_windows(training, settings)
    rows: list[dict[str, object]] = []
    for candidate in _configured_mlp_candidates(settings):
        for index, window in enumerate(windows, start=1):
            candidate_kwargs = dict(kwargs)
            candidate_kwargs.update(candidate)
            candidate_kwargs.update(
                {
                    "mlp_validation_fraction": float(settings.get("mlp_validation_fraction", 0.10)),
                    "start_time": window["train_start"].strftime("%Y-%m-%d %H:%M:%S"),
                    "split_datetime": window["split_ts"].strftime("%Y-%m-%d %H:%M:%S"),
                    "end_time": window["end_ts"].strftime("%Y-%m-%d %H:%M:%S"),
                    "save_model": False,
                    "model_output_directory": str(model_dir),
                    "verbose": False,
                }
            )
            _prediction, stats = train_fn(region, str(training_dir), **candidate_kwargs)
            row = {
                **candidate,
                "window_index": index,
                "train_start": candidate_kwargs["start_time"],
                "split_datetime": candidate_kwargs["split_datetime"],
                "validation_end": candidate_kwargs["end_time"],
                metric: _metric_value(stats, metric),
            }
            rows.append(row)

    tuning = pd.DataFrame(rows)
    tuning_dir = training_dir.parent / "tuning"
    tuning_dir.mkdir(parents=True, exist_ok=True)
    tuning_path = tuning_dir / f"{config.region_code}_mlp_tuning.csv"
    tuning.to_csv(tuning_path, index=False)
    valid = tuning.dropna(subset=[metric])
    if valid.empty:
        raise ValueError(f"Rolling MLP selection produced no finite {metric} values.")
    summary = valid.groupby(["mlp_hidden_layer_sizes", "mlp_max_iter"], as_index=False).agg(
        windows_evaluated=(metric, "size"),
        selection_metric_mean=(metric, "mean"),
    )
    eligible = summary[summary["windows_evaluated"] == len(windows)]
    if eligible.empty:
        eligible = summary
    best = eligible.sort_values("selection_metric_mean", ascending=True).iloc[0]
    return {
        "mlp_hidden_layer_sizes": int(best["mlp_hidden_layer_sizes"]),
        "mlp_max_iter": int(best["mlp_max_iter"]),
    }


def _select_mlp_candidate_or_default(
    *,
    train_fn,
    config: WxDataConfig,
    training: pd.DataFrame,
    training_dir: Path,
    model_dir: Path,
    kwargs: dict[str, Any],
) -> dict[str, int]:
    """Select an MLP candidate, falling back when history is too short to tune."""

    try:
        return _select_mlp_candidate(
            train_fn=train_fn,
            config=config,
            training=training,
            training_dir=training_dir,
            model_dir=model_dir,
            kwargs=kwargs,
        )
    except ValueError as exc:
        if str(exc) != ROLLING_SELECTION_SHORT_HISTORY_ERROR:
            raise
        candidate = _configured_mlp_candidates(load_settings(config))[0]
        print(
            f"[load] rolling MLP selection skipped for {config.region_code}: {exc}; "
            f"using mlp_hidden_layer_sizes={candidate['mlp_hidden_layer_sizes']} "
            f"mlp_max_iter={candidate['mlp_max_iter']}",
            flush=True,
        )
        return candidate


def _train_tell_model(config: WxDataConfig, selection: SourceSelection) -> dict[str, object]:
    """Train one TELL model and return the paths/settings needed to predict."""

    from tell.mlp_train import train

    region = _tell_region(config)
    training_years = list(tell_training_years(config))
    settings = load_settings(config)
    training_selection = _training_selection(config, selection)
    development_years, _final_test_years = _split_development_and_test_years(training_years, settings)
    training_context = _previous_load_weather_context(config, training_selection, min(training_years))
    tell_root = config.paths["tell"] / config.region_code / region
    training_dir = tell_root / "training"
    prediction_dir = tell_root / "prediction"
    model_dir = config.paths["load_models"] / config.region_code / region
    training_dir.mkdir(parents=True, exist_ok=True)
    prediction_dir.mkdir(parents=True, exist_ok=True)
    model_dir.mkdir(parents=True, exist_ok=True)

    print(
        f"[load] train {config.region_code} TELL region {region} "
        f"using {training_selection.load_weather_source} years {min(training_years)}-{max(training_years)}",
        flush=True,
    )
    if training_context is not None:
        print(
            f"[load] rolling context for training starts with "
            f"{training_context.year} {training_context.load_weather_source}",
            flush=True,
        )
    training = _tell_training_frame(config, training_selection, training_years)
    kwargs = _tell_kwargs(config, replace(training_selection, year=max(training_years)))
    development_training = training[training["year"].isin(development_years)].copy()
    model_training = _model_training_frame(development_training, settings)
    kwargs["x_variables"] = _effective_x_variables(model_training, list(kwargs["x_variables"]))
    # TELL itself only drops bad Load rows, so wxdata drops missing predictors first,
    # just like tell_hourly_load_fcst_ba_weather_new_v2.py.
    model_training = model_training.dropna(subset=kwargs["x_variables"] + kwargs["y_variables"]).copy()
    if model_training.empty:
        raise ValueError("No TELL training rows remain after dropping missing selected predictors.")
    for stale_tuning_file in training_dir.glob("*_mlp_tuning.csv"):
        stale_tuning_file.unlink()
    model_training.to_csv(training_dir / f"{region}_training.csv", index=False)
    (training_dir / f"{region}_x_variables.txt").write_text(
        "\n".join(kwargs["x_variables"]) + "\n",
        encoding="utf-8",
    )
    if str(settings.get("mlp_selection", "")).lower() == "rolling":
        kwargs.update(
            _select_mlp_candidate_or_default(
                train_fn=train,
                config=config,
                training=model_training,
                training_dir=training_dir,
                model_dir=model_dir,
                kwargs=kwargs,
            )
        )
        final_last_ts = pd.to_datetime(model_training["Time_UTC"], utc=True).max()
        final_split = final_last_ts - pd.Timedelta(days=int(settings.get("train_holdout_days", 30)))
        train_start = pd.to_datetime(model_training["Time_UTC"], utc=True).min()
        kwargs.update(
            {
                "start_time": train_start.strftime("%Y-%m-%d %H:%M:%S"),
                "split_datetime": final_split.strftime("%Y-%m-%d %H:%M:%S"),
                "end_time": final_last_ts.strftime("%Y-%m-%d %H:%M:%S"),
                "mlp_validation_fraction": float(settings.get("mlp_validation_fraction", 0.10)),
            }
        )
    kwargs.update({"save_model": True, "model_output_directory": str(model_dir)})
    train(region, str(training_dir), **kwargs)
    return {
        "region": region,
        "prediction_dir": prediction_dir,
        "model_dir": model_dir,
        "kwargs": kwargs,
        "training_weather_source": training_selection.load_weather_source,
        **{
            f"training_{key}": value
            for key, value in _load_weather_context_summary(training_context).items()
        },
    }


def _predict_tell_load(
    config: WxDataConfig,
    selection: SourceSelection,
    trained: dict[str, object],
) -> Path:
    """Predict one target year from an already trained TELL model."""

    from tell.mlp_predict import predict

    region = str(trained["region"])
    prediction_dir = Path(trained["prediction_dir"])
    model_dir = Path(trained["model_dir"])
    kwargs = dict(trained["kwargs"])
    print(
        f"[load] predict {config.region_code} TELL region {region} "
        f"{selection.year} from {selection.load_weather_source}",
        flush=True,
    )
    prediction_context = _previous_load_weather_context(config, selection, selection.year)
    if prediction_context is not None:
        print(
            f"[load] rolling context for {selection.year} starts with "
            f"{prediction_context.year} {prediction_context.load_weather_source}",
            flush=True,
        )
    target_frame = _tell_prediction_frame(
        config,
        selection,
        selection.year,
        x_variables=list(kwargs["x_variables"]),
    )
    target_frame.to_csv(
        prediction_dir / f"{region}_weather_{selection.year}.csv",
        index=False,
    )
    prediction = predict(
        region,
        int(selection.year),
        str(prediction_dir),
        model_output_directory=str(model_dir),
        x_variables=kwargs["x_variables"],
        y_variables=kwargs["y_variables"],
        add_dayofweek_xvars=kwargs["add_dayofweek_xvars"],
        verbose=kwargs["verbose"],
    )
    out = pd.DataFrame(
        {
            "time_utc": _normalize_time_column(prediction, "Time_UTC"),
            "load_mw": pd.to_numeric(prediction["Load"], errors="coerce"),
        }
    ).dropna(subset=["time_utc"])
    out_path = load_output_path(config, selection)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.loc[:, LOAD_COLUMNS].to_csv(out_path, index=False)
    return out_path


def tell_forecast(config: WxDataConfig, selection: SourceSelection) -> Path:
    """Train and predict hourly load with TELL's MLP API."""

    trained = _train_tell_model(config, selection)
    return _predict_tell_load(config, selection, trained)


def _optional_resolved_path(config: WxDataConfig, value: object) -> Path | None:
    if value in (None, ""):
        return None
    return _resolve_local_path(config, value)


def _tell_predict_paths(config: WxDataConfig) -> dict[str, Path]:
    settings = load_settings(config)
    region = _tell_region(config)
    tell_root = config.paths["tell"] / config.region_code / region
    return {
        "model_dir": _optional_resolved_path(
            config,
            settings.get("model_dir") or settings.get("model_output_directory"),
        )
        or config.paths["load_models"] / config.region_code / region,
        "prediction_dir": _optional_resolved_path(config, settings.get("prediction_dir"))
        or tell_root / "prediction",
        "x_variables_path": _optional_resolved_path(config, settings.get("x_variables_path"))
        or tell_root / "training" / f"{region}_x_variables.txt",
    }


def _read_saved_tell_x_variables(path: Path) -> list[str]:
    if not path.exists():
        raise FileNotFoundError(f"Missing saved TELL predictor list: {path}")
    variables = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not variables:
        raise ValueError(f"Saved TELL predictor list is empty: {path}")
    return variables


def _load_saved_tell_model(config: WxDataConfig) -> dict[str, object]:
    """Return the saved TELL model context used by load.mode=tell_predict."""

    settings = load_settings(config)
    region = _tell_region(config)
    paths = _tell_predict_paths(config)
    model_dir = paths["model_dir"]
    if not model_dir.exists():
        raise FileNotFoundError(f"Missing saved TELL model directory: {model_dir}")
    model_files = sorted(model_dir.glob(f"{region}_*.joblib"))
    if not model_files:
        raise FileNotFoundError(f"No saved TELL model files found in {model_dir} for region {region}.")
    x_variables = _read_saved_tell_x_variables(paths["x_variables_path"])
    paths["prediction_dir"].mkdir(parents=True, exist_ok=True)
    return {
        "region": region,
        "prediction_dir": paths["prediction_dir"],
        "model_dir": model_dir,
        "kwargs": {
            "x_variables": x_variables,
            "y_variables": ["Load"],
            "add_dayofweek_xvars": bool(settings.get("add_dayofweek_xvars", False)),
            "verbose": bool(settings.get("verbose", False)),
        },
        "training_weather_source": settings.get("training_weather_source", ""),
    }


def tell_predict_forecast(config: WxDataConfig, selection: SourceSelection) -> Path:
    """Predict hourly load from existing TELL model artifacts without retraining."""

    trained = _load_saved_tell_model(config)
    return _predict_tell_load(config, selection, trained)


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    text = str(value).strip().lower()
    return text in {"1", "true", "yes", "y", "on"}


def use_miso_load_subregions(config: WxDataConfig) -> bool:
    """Return whether MISO should be forecast from its TELL subregions."""

    settings = load_settings(config)
    enabled = _as_bool(settings.get("miso_subregions"))
    if not enabled:
        return False
    if config.region_code.upper() != "MISO":
        raise ValueError("load.miso_subregions is only valid for region_code: MISO.")
    return True


def miso_subregion_load_components(config: WxDataConfig) -> list[dict[str, str]]:
    """Return the fixed MISO TELL subregions used for separate load forecasts."""

    if not use_miso_load_subregions(config):
        return []
    return [
        {
            **component,
            "region_code": component["ba_code"],
        }
        for component in MISO_SUBREGION_COMPONENTS
    ]


def miso_subregion_config(config: WxDataConfig, subregion: dict[str, str]) -> WxDataConfig:
    """Return a child config scoped to one MISO subregion."""

    settings = dict(config.settings)
    load = dict(load_settings(config))
    load["ba_code"] = subregion["ba_code"]
    load["tell_region"] = subregion["tell_region"]
    load["ba_weather_code"] = subregion["ba_weather_code"]
    load["local_timezone"] = local_timezone_for_region(subregion["ba_code"])
    load["miso_subregions"] = False
    settings["load"] = load
    return replace(config, region_code=subregion["region_code"], settings=settings)


def miso_subregion_configs(config: WxDataConfig) -> list[WxDataConfig]:
    """Return child configs for each configured MISO load subregion."""

    return [
        miso_subregion_config(config, subregion)
        for subregion in miso_subregion_load_components(config)
    ]


def miso_load_configs(config: WxDataConfig) -> list[WxDataConfig]:
    """Return direct MISO plus subregion configs, or just the input config."""

    if not use_miso_load_subregions(config):
        return [config]
    return [config, *miso_subregion_configs(config)]


def _renewable_settings(config: WxDataConfig) -> dict[str, Any]:
    settings = config.settings.get("renewables", {})
    return settings if isinstance(settings, dict) else {}


def use_miso_renewable_subregions(config: WxDataConfig) -> bool:
    """Return whether MISO renewables should be written by LRZ subregion."""

    enabled = _as_bool(_renewable_settings(config).get("miso_subregions"))
    if not enabled:
        return False
    if config.region_code.upper() != "MISO":
        raise ValueError("renewables.miso_subregions is only valid for region_code: MISO.")
    return True


def miso_renewable_subregion_components(config: WxDataConfig) -> list[dict[str, object]]:
    """Return the fixed MISO LRZ groups used for renewable outputs."""

    if not use_miso_renewable_subregions(config):
        return []
    return [dict(component) for component in MISO_RENEWABLE_COMPONENTS]


def miso_renewable_subregion_config(
    config: WxDataConfig,
    subregion: dict[str, object],
) -> WxDataConfig:
    """Return a child config scoped to one MISO renewable subregion."""

    settings = dict(config.settings)
    renewables = dict(_renewable_settings(config))
    renewables["miso_subregions"] = False
    settings["renewables"] = renewables
    return replace(config, region_code=str(subregion["ba_code"]), settings=settings)


def miso_renewable_subregion_configs(config: WxDataConfig) -> list[WxDataConfig]:
    """Return child configs for each configured MISO renewable subregion."""

    return [
        miso_renewable_subregion_config(config, subregion)
        for subregion in miso_renewable_subregion_components(config)
    ]


def forecast_selection(config: WxDataConfig, selection: SourceSelection) -> Path:
    """Write hourly load forecast output for one selection."""

    mode = load_mode(config)
    if mode == "actual_passthrough":
        return actual_passthrough(config, selection)
    if mode == "tell":
        return tell_forecast(config, selection)
    if mode == "tell_predict":
        return tell_predict_forecast(config, selection)
    raise ValueError(f"Unsupported load.mode: {mode}")


def manifest_path(config: WxDataConfig) -> Path:
    """Return the load forecast manifest path."""

    return config.paths["manifests"] / f"{config.region_code}_load_forecast_manifest.csv"


def planned_load_forecasts(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the load forecast CSVs that a forecast command would touch."""

    rows: list[dict[str, object]] = []
    target_configs = miso_load_configs(config)
    for year in config.target_years:
        if years is not None and year not in years:
            continue
        for selection in selections_for_year(config.source_windows, year):
            for target_config in target_configs:
                mode = load_mode(target_config)
                input_weather = load_weather_path(target_config, selection)
                training_selection = _training_selection(target_config, selection)
                training_source = training_selection.load_weather_source
                training_years = [int(year) for year in tell_training_years(target_config)]
                training_context = None
                if mode == "tell" and training_years:
                    training_context = _previous_load_weather_context(
                        target_config,
                        training_selection,
                        min(training_years),
                    )
                prediction_context = _previous_load_weather_context(
                    target_config,
                    selection,
                    selection.year,
                )
                training_inputs = (
                    tuple()
                    if mode == "tell_predict"
                    else _training_weather_paths(target_config, selection)
                )
                prediction_context_inputs = (
                    (str(load_weather_path(target_config, prediction_context)),)
                    if prediction_context is not None
                    else ()
                )
                out_path = load_output_path(target_config, selection)
                artifact_inputs: tuple[str, ...] = tuple()
                if mode == "tell_predict":
                    artifact_paths = _tell_predict_paths(target_config)
                    artifact_inputs = (
                        str(artifact_paths["model_dir"]),
                        str(artifact_paths["x_variables_path"]),
                    )
                all_inputs = tuple(
                    dict.fromkeys(
                        (
                            str(input_weather),
                            *prediction_context_inputs,
                            *training_inputs,
                            *artifact_inputs,
                        )
                    )
                )
                missing_inputs = [path for path in all_inputs if not Path(path).exists()]
                rows.append(
                    {
                        "label": f"{target_config.region_code} load forecast {selection.year}",
                        "region_code": target_config.region_code,
                        "year": selection.year,
                        "forecast_case": selection.forecast_case,
                        "load_mode": mode,
                        "training_weather_source": training_source,
                        **{
                            f"training_{key}": value
                            for key, value in _load_weather_context_summary(training_context).items()
                        },
                        **{
                            f"prediction_{key}": value
                            for key, value in _load_weather_context_summary(prediction_context).items()
                        },
                        "inputs": all_inputs,
                        "output_csv": str(out_path),
                        "file_format": "csv",
                        "expected_columns": LOAD_COLUMNS,
                        "action": (
                            "missing input"
                            if missing_inputs
                            else "overwrite" if out_path.exists() else "create"
                        ),
                    }
                )
    return rows


def forecast_load(config: WxDataConfig, *, years: set[int] | None = None) -> Path:
    """Run load forecasts for all configured selections."""

    rows: list[dict[str, object]] = []
    target_configs = miso_load_configs(config)
    multi_target = len(target_configs) > 1
    target_selections = [
        selection
        for year in config.target_years
        if years is None or year in years
        for selection in selections_for_year(config.source_windows, year)
    ]
    train_once = load_mode(config) == "tell" and bool(load_settings(config).get("training_weather_source"))
    for target_config in target_configs:
        trained: dict[str, object] | None = None
        if train_once and target_selections:
            trained = _train_tell_model(target_config, target_selections[0])
        for selection in target_selections:
            out_path = load_output_path(target_config, selection)
            training_selection = _training_selection(target_config, selection)
            training_years = [int(year) for year in tell_training_years(target_config)]
            training_context = (
                _previous_load_weather_context(target_config, training_selection, min(training_years))
                if training_years
                else None
            )
            prediction_context = _previous_load_weather_context(
                target_config,
                selection,
                selection.year,
            )
            row: dict[str, object] = {
                "region_code": config.region_code,
                "subregion_ba_code": target_config.region_code if multi_target else "",
                "subregion_region_code": target_config.region_code if multi_target else "",
                "tell_region": _tell_region(target_config),
                "year": selection.year,
                "forecast_case": selection.forecast_case,
                "load_mode": load_mode(target_config),
                "training_weather_source": training_selection.load_weather_source,
                "load_weather_source": selection.load_weather_source,
                **{
                    f"training_{key}": value
                    for key, value in _load_weather_context_summary(training_context).items()
                },
                **{
                    f"prediction_{key}": value
                    for key, value in _load_weather_context_summary(prediction_context).items()
                },
                "output_csv": str(out_path),
                "status": "pending",
                "error": "",
            }
            try:
                if trained is not None:
                    written = _predict_tell_load(target_config, selection, trained)
                else:
                    written = forecast_selection(target_config, selection)
                row["status"] = "ok"
                row["output_csv"] = str(written)
                row["rows_written"] = len(pd.read_csv(written))
            except Exception as exc:
                row["status"] = "error"
                row["error"] = str(exc)
            rows.append(row)

    manifest = manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Load forecast had {len(errors)} error(s). See {manifest}.")
    return manifest
