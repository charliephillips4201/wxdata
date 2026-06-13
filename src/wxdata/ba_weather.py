"""Aggregate county weather HDF5 files to BA-level TELL weather CSVs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import h5py
import numpy as np
import pandas as pd

from wxdata.artifacts import county_weather_h5_path, load_weather_path
from wxdata.config import WxDataConfig, resolve_config_path
from wxdata.county_weather import load_weather_dataset_sources
from wxdata.sources import SourceSelection, weather_selections

LOAD_WEATHER_OUTPUT_COLUMNS = (
    "time_utc",
    "temperature_2m",
    "specifichumidity_2m",
    "windspeed_10m",
    "ghi",
    "relativehumidity_2m",
    "pressure_0m",
)
LOAD_WEATHER_CORE_COLUMNS = LOAD_WEATHER_OUTPUT_COLUMNS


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


def _decode_time_values(values: np.ndarray) -> list[str]:
    return [value.decode() if isinstance(value, bytes) else str(value) for value in values]


def _load_weather_settings(config: WxDataConfig) -> dict[str, Any]:
    settings = config.settings.get("load", {})
    return settings if isinstance(settings, dict) else {}


def _resolve_local_path(config: WxDataConfig, value: object) -> Path:
    return resolve_config_path(config, value)


def _normalize_fips(value: object) -> str:
    if pd.isna(value):
        return ""
    try:
        return str(int(float(str(value).strip()))).zfill(5)
    except Exception:
        return str(value).strip().zfill(5)


def _write_load_weather_frame(frame: pd.DataFrame, out_path: Path, config: WxDataConfig) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    missing = [column for column in LOAD_WEATHER_OUTPUT_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"BA weather frame is missing required columns: {', '.join(missing)}")
    frame.loc[:, LOAD_WEATHER_OUTPUT_COLUMNS].to_csv(out_path, index=False)


def _to_celsius_array(values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return arr - 273.15 if np.nanmedian(arr) > 150 else arr


def _to_hpa_array(values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return arr / 100.0 if np.nanmedian(arr) > 2000 else arr


def _to_pa_array(values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return arr * 100.0 if np.nanmedian(arr) < 2000 else arr


def _specific_humidity_from_rh(
    temp_values: np.ndarray,
    rh_values: np.ndarray,
    pressure_values: np.ndarray,
) -> np.ndarray:
    temp_c = _to_celsius_array(temp_values)
    relative_humidity = np.asarray(rh_values, dtype=float)
    rh_frac = np.where(relative_humidity > 1.0, relative_humidity / 100.0, relative_humidity)
    pressure_hpa = _to_hpa_array(pressure_values)
    es = 6.112 * np.exp((17.67 * temp_c) / (temp_c + 243.5))
    vapor = rh_frac * es
    return (0.622 * vapor) / (pressure_hpa - 0.378 * vapor)


def _mapping_candidates(config: WxDataConfig) -> list[Path]:
    settings = _load_weather_settings(config)
    candidates: list[Path] = []
    if settings.get("county_mapping_csv"):
        candidates.append(_resolve_local_path(config, settings["county_mapping_csv"]))
    candidates.append(config.paths["inputs_root"] / "county_mapping" / "ba_service_territory_2019.csv")
    root = settings.get("compiled_inputs_root")
    if root:
        candidates.append(
            _resolve_local_path(config, root) / f"{config.region_code}_county_mapping.csv"
        )
    return candidates


def _load_region_counties(config: WxDataConfig) -> list[str]:
    for path in _mapping_candidates(config):
        if not path.exists():
            continue
        frame = pd.read_csv(path, dtype=str)
        ba_column = _pick_column(frame, ("BA_Code", "ba_code"), required=False)
        original_frame = frame
        if ba_column:
            frame = frame[frame[ba_column].astype(str).str.upper() == config.region_code.upper()].copy()
            if frame.empty and config.region_code.upper() == "MISO":
                # The county mapping stores MISO as its TELL subregions. The
                # direct MISO forecast uses the union of those subregion counties.
                from wxdata.load import MISO_SUBREGION_COMPONENTS

                subregion_codes = {component["ba_code"] for component in MISO_SUBREGION_COMPONENTS}
                frame = original_frame[
                    original_frame[ba_column].astype(str).str.upper().isin(subregion_codes)
                ].copy()
            if frame.empty:
                continue
        column = _pick_column(frame, ("County_FIPS", "county_FIPS", "county_fips"), required=True)
        assert column is not None
        counties = frame[column].apply(_normalize_fips).drop_duplicates().tolist()
        counties = [county for county in counties if county]
        if counties:
            return counties
    raise FileNotFoundError(
        f"Missing county mapping for {config.region_code}. Tried: "
        + ", ".join(str(path) for path in _mapping_candidates(config))
    )


def _population_csv_path(config: WxDataConfig) -> Path:
    settings = _load_weather_settings(config)
    if settings.get("population_csv"):
        return _resolve_local_path(config, settings["population_csv"])
    default_input = resolve_config_path(
        config,
        "{inputs_root}/population/county_populations_2000_to_2020.csv",
    )
    return default_input


def _load_population_weights(config: WxDataConfig, county_fips: list[str]) -> pd.Series:
    path = _population_csv_path(config)
    if not path.exists():
        # Population file is optional for tests; real runs should include it.
        return pd.Series(1.0, index=pd.Index(county_fips, name="county_fips"), name="weight")
    frame = pd.read_csv(path, dtype=str)
    fips_col = _pick_column(frame, ("county_FIPS", "County_FIPS", "FIPS", "county_fips"), required=True)
    year = int(_load_weather_settings(config).get("static_population_year", 2020))
    candidates = (f"pop_{year}", str(year), "population", "Population")
    pop_col = _pick_column(frame, candidates, required=False)
    if pop_col is None:
        pop_columns = [col for col in frame.columns if col.startswith("pop_")]
        pop_col = sorted(pop_columns)[-1] if pop_columns else None
    if pop_col is None:
        return pd.Series(1.0, index=pd.Index(county_fips, name="county_fips"), name="weight")
    assert fips_col is not None
    pop = pd.DataFrame(
        {
            "county_fips": frame[fips_col].apply(_normalize_fips),
            "weight": pd.to_numeric(frame[pop_col], errors="coerce"),
        }
    ).dropna(subset=["weight"])
    series = pop.drop_duplicates("county_fips").set_index("county_fips")["weight"]
    series = series.reindex(county_fips).dropna()
    if series.empty or float(series.sum()) <= 0:
        return pd.Series(1.0, index=pd.Index(county_fips, name="county_fips"), name="weight")
    return series


def _county_dataset_candidates(variable: str, source: str) -> tuple[str, ...]:
    if variable in {"temp", "q", "wind", "rh", "pressure_hpa"}:
        raise ValueError(f"Unsupported BA weather variable alias: {variable}")
    if variable in {
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
    }:
        return (variable,)
    return (variable,)


def _read_county_values(
    h5_file: h5py.File,
    candidates: tuple[str, ...],
    indices: list[int],
    path: Path,
) -> np.ndarray:
    for candidate in candidates:
        if candidate in h5_file:
            return np.asarray(h5_file[candidate][:, indices], dtype=float)
    raise KeyError(f"{path} is missing one of: {', '.join(candidates)}")


def _county_weighted_frame(
    path: Path,
    counties: list[str],
    weights: pd.Series,
    variable: str,
    source: str,
) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(path)
    with h5py.File(path, "r") as h5_file:
        h5_counties = _decode_time_values(h5_file["county_fips"][:])
        positions = {str(fips).zfill(5): idx for idx, fips in enumerate(h5_counties)}
        selected = [fips for fips in counties if fips in positions and fips in weights.index]
        if not selected:
            raise ValueError(f"No overlapping counties between {path} and mapping.")
        indices = [positions[fips] for fips in selected]
        selected_weights = weights.reindex(selected).to_numpy(dtype=float)
        if variable == "specifichumidity_2m" and source.lower() in {"wtk", "sup3rcc"}:
            if all(key in h5_file for key in ("temperature_2m", "relativehumidity_2m", "pressure_0m")):
                values = _specific_humidity_from_rh(
                    _read_county_values(h5_file, ("temperature_2m",), indices, path),
                    _read_county_values(h5_file, ("relativehumidity_2m",), indices, path),
                    _read_county_values(h5_file, ("pressure_0m",), indices, path),
                )
            else:
                raise KeyError(
                    f"{path} is missing temperature_2m, relativehumidity_2m, and pressure_0m "
                    "needed to derive specifichumidity_2m."
                )
        else:
            values = _read_county_values(
                h5_file,
                _county_dataset_candidates(variable, source),
                indices,
                path,
            )
            if variable == "temperature_2m":
                values = _to_celsius_array(values)
            elif variable == "pressure_0m":
                values = _to_pa_array(values)
        time_utc = _decode_time_values(h5_file["time_utc"][:])
    if not np.isfinite(selected_weights).any() or np.nansum(selected_weights) <= 0:
        averaged = np.nanmean(values, axis=1)
    else:
        averaged = np.average(values, axis=1, weights=selected_weights)
    frame = pd.DataFrame({"time_utc": time_utc, variable: averaged})
    frame["time_utc"] = pd.to_datetime(frame["time_utc"], errors="coerce", utc=True)
    frame = frame.dropna(subset=["time_utc"])
    frame = frame.loc[frame["time_utc"].dt.minute == 0].copy()
    frame["time_utc"] = frame["time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return frame.drop_duplicates(subset=["time_utc"], keep="last")


def _source_for_load_variable(selection: SourceSelection, variable: str) -> str:
    sources = load_weather_dataset_sources(selection.load_weather_source)
    if variable == "ghi":
        if "nsrdb" in sources:
            return "nsrdb"
        if "sup3rcc" in sources:
            return "sup3rcc"
    for source in sources:
        if source != "nsrdb":
            return source
    return sources[0]


def write_load_weather_forcing(config: WxDataConfig, selection: SourceSelection) -> dict[str, object]:
    """Create TELL-compatible BA weather from county weather H5s."""

    out_path = load_weather_path(config, selection)
    row: dict[str, object] = {
        "region_code": config.region_code,
        "year": selection.year,
        "forecast_case": selection.forecast_case,
        "kind": "load_weather",
        "source": selection.load_weather_source,
        "resource_path": "",
        "mapping_csv": "",
        "gids": "",
        "variables": ",".join(LOAD_WEATHER_OUTPUT_COLUMNS[1:]),
        "status": "pending",
        "output_csv": str(out_path),
        "error": "",
    }

    counties = _load_region_counties(config)
    weights = _load_population_weights(config, counties)
    frames = []
    inputs = []
    # Atmospheric variables come from WTK or BC-HRRR while GHI comes from NSRDB.
    for variable in LOAD_WEATHER_OUTPUT_COLUMNS[1:]:
        source = _source_for_load_variable(selection, variable)
        path = county_weather_h5_path(
            config,
            source=source,
            year=selection.year,
            climate_model=selection.climate_model,
        )
        inputs.append(str(path))
        frames.append(_county_weighted_frame(path, counties, weights, variable, source))

    frame = frames[0]
    for next_frame in frames[1:]:
        frame = frame.merge(next_frame, on="time_utc", how="inner")
    frame = frame[list(LOAD_WEATHER_OUTPUT_COLUMNS)].dropna()
    _write_load_weather_frame(frame, out_path, config)
    row["status"] = "ok"
    row["rows_written"] = len(frame)
    row["input_path"] = ";".join(dict.fromkeys(inputs))
    row["mapping_csv"] = ";".join(str(path) for path in _mapping_candidates(config) if path.exists())
    return row


def _load_weather_configs(config: WxDataConfig) -> list[WxDataConfig]:
    from wxdata.load import miso_load_configs

    return miso_load_configs(config)


def load_weather_manifest_path(config: WxDataConfig) -> Path:
    return config.paths["manifests"] / f"{config.region_code}_load_weather_manifest.csv"


def planned_load_weather_aggregation(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the BA-weather CSVs that an aggregate command would touch."""

    rows: list[dict[str, object]] = []
    for selection in weather_selections(config):
        if years is not None and selection.year not in years:
            continue
        input_paths = []
        for source in load_weather_dataset_sources(selection.load_weather_source):
            input_paths.append(
                str(
                    county_weather_h5_path(
                        config,
                        source=source,
                        year=selection.year,
                        climate_model=selection.climate_model,
                    )
                )
            )
        for target_config in _load_weather_configs(config):
            out_path = load_weather_path(target_config, selection)
            action = "overwrite" if out_path.exists() else "create"
            rows.append(
                {
                    "label": (
                        f"{target_config.region_code} BA weather "
                        f"{selection.load_weather_source} {selection.year}"
                    ),
                    "region_code": target_config.region_code,
                    "year": selection.year,
                    "forecast_case": selection.forecast_case,
                    "source": selection.load_weather_source,
                    "inputs": input_paths,
                    "mapping_csv": [str(path) for path in _mapping_candidates(target_config)],
                    "output_csv": str(out_path),
                    "file_format": "csv",
                    "expected_columns": LOAD_WEATHER_OUTPUT_COLUMNS,
                    "action": action,
                }
            )
    return rows


def aggregate_load_weather(config: WxDataConfig, *, years: set[int] | None = None) -> Path:
    """Aggregate county weather HDF5 files to BA-level TELL weather CSVs."""

    rows: list[dict[str, object]] = []
    for selection in weather_selections(config):
        if years is not None and selection.year not in years:
            continue
        for target_config in _load_weather_configs(config):
            try:
                rows.append(write_load_weather_forcing(target_config, selection))
            except Exception as exc:
                rows.append(
                    {
                        "region_code": target_config.region_code,
                        "year": selection.year,
                        "forecast_case": selection.forecast_case,
                        "kind": "load_weather",
                        "source": selection.load_weather_source,
                        "resource_path": "",
                        "mapping_csv": "",
                        "gids": "",
                        "variables": ",".join(LOAD_WEATHER_OUTPUT_COLUMNS[1:]),
                        "status": "error",
                        "output_csv": str(load_weather_path(target_config, selection)),
                        "error": str(exc),
                    }
                )

    manifest = load_weather_manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Load-weather aggregation had {len(errors)} error(s). See {manifest}.")
    return manifest
