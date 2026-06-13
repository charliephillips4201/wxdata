"""Download county-centroid load-weather HDF5 files from HSDS."""

from __future__ import annotations

import time
from pathlib import Path

import h5py
import numpy as np
import pandas as pd

from wxdata.artifacts import county_weather_h5_path
from wxdata.config import WxDataConfig, resolve_config_path
from wxdata.hsds import (
    _chunk_size,
    _open_resource,
    _read_array_with_retry,
    _reopen_handler,
    _resolve_key,
    _retry_call,
    _time_index_and_selection_for_source,
    _time_strings,
    hsds_kwargs,
)
from wxdata.progress import print_chunk, print_chunk_start, print_file_done, print_file_start
from wxdata.resource_registry import resource_path
from wxdata.sources import SourceSelection, weather_selections


def _resolve_local_path(config: WxDataConfig, value: object) -> Path:
    return resolve_config_path(config, value)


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


LOAD_WEATHER_SOURCE_DATASETS = {
    "wtk": ("wtk",),
    "wtk_nsrdb": ("wtk", "nsrdb"),
    "bchrrr": ("bchrrr",),
    "bchrrr_nsrdb": ("bchrrr", "nsrdb"),
    "sup3rcc": ("sup3rcc",),
}


def load_weather_dataset_sources(load_weather_source: str) -> tuple[str, ...]:
    """Return source H5s needed to build one BA load-weather CSV."""

    key = str(load_weather_source).strip().lower()
    if key in LOAD_WEATHER_SOURCE_DATASETS:
        return LOAD_WEATHER_SOURCE_DATASETS[key]
    parts = tuple(part for part in key.split("_") if part)
    if parts and all(part in {"wtk", "bchrrr", "nsrdb", "sup3rcc"} for part in parts):
        return parts
    raise ValueError(f"Unsupported load weather source: {load_weather_source}")


def load_county_variables_for(source: str) -> dict[str, tuple[str, ...]]:
    """Return raw HSDS variables written to county H5s and key candidates."""

    key = source.lower()
    if key == "nsrdb":
        return {"ghi": ("ghi",)}
    if key == "bchrrr":
        return {
            "temperature_2m": ("temperature_2m",),
            "windspeed_10m": ("windspeed_10m",),
            "relativehumidity_2m": ("relativehumidity_2m",),
            "pressure_0m": ("pressure_0m",),
            "specifichumidity_2m": ("specifichumidity_2m",),
        }
    if key in {"wtk", "sup3rcc"}:
        variables = {
            "temperature_2m": ("temperature_2m",),
            "windspeed_10m": ("windspeed_10m",),
            "relativehumidity_2m": ("relativehumidity_2m",),
            "pressure_0m": ("pressure_0m",),
        }
        if key == "sup3rcc":
            variables["ghi"] = ("ghi",)
        return variables
    raise ValueError(f"Unsupported county weather source: {source}")


def load_county_download_variables_for(source: str) -> tuple[str, ...]:
    """Return county variables read directly from HSDS."""

    return tuple(load_county_variables_for(source))


def _complete_county_weather_h5(path: Path, expected_vars: dict[str, tuple[str, ...]]) -> bool:
    if not path.exists():
        return False
    try:
        with h5py.File(path, "r") as h5_file:
            required = {"time_utc", "county_fips", "gids", *expected_vars.keys()}
            return required.issubset(set(h5_file.keys()))
    except OSError:
        return False


def _county_centroids_path(config: WxDataConfig) -> Path:
    settings = config.settings.get("weather", {})
    settings = settings if isinstance(settings, dict) else {}
    raw = settings.get("county_centroids_csv")
    if raw:
        return _resolve_local_path(config, raw)
    return config.paths["inputs_root"] / "county_centroids" / "county_population_centroids_regridded.csv"


def _read_county_centroids(config: WxDataConfig, source: str) -> tuple[pd.DataFrame, np.ndarray]:
    path = _county_centroids_path(config)
    if not path.exists():
        raise FileNotFoundError(
            f"Missing county centroid regrid CSV: {path}. "
            "Build or copy this file into inputs/county_centroids before downloading county weather."
        )
    frame = pd.read_csv(path, dtype={"county_FIPS": str, "County_FIPS": str})
    fips_col = _pick_column(frame, ("county_FIPS", "County_FIPS", "county_fips"), required=True)
    gid_col = _pick_column(frame, (f"{source}_gid", "gid"), required=True)
    lat_col = _pick_column(frame, ("county_pop_lat", "latitude", "lat"), required=True)
    lon_col = _pick_column(frame, ("county_pop_lon", "longitude", "lon"), required=True)
    assert fips_col and gid_col and lat_col and lon_col
    out = pd.DataFrame(
        {
            "county_fips": frame[fips_col].astype(str).str.zfill(5),
            "gid": pd.to_numeric(frame[gid_col], errors="coerce"),
            "latitude": pd.to_numeric(frame[lat_col], errors="coerce"),
            "longitude": pd.to_numeric(frame[lon_col], errors="coerce"),
        }
    ).dropna(subset=["gid"])
    out["gid"] = out["gid"].astype(int)
    return out.reset_index(drop=True), out["gid"].to_numpy(dtype=int)


def _try_resolve_key(
    config: WxDataConfig,
    handler_ref: dict[str, object],
    candidates: tuple[str, ...],
    gids: np.ndarray,
    *,
    time_selection: slice | None = None,
) -> str | None:
    try:
        return _resolve_key(config, handler_ref, candidates, gids, time_selection=time_selection)
    except ValueError:
        return None


def download_county_weather_h5(
    config: WxDataConfig,
    *,
    selection: SourceSelection,
    source: str,
    api_key: str | None = None,
    hsds_profile: str | None = None,
    progress_label: str | None = None,
) -> dict[str, object]:
    """Extract all county-centroid load-weather variables into one source/year HDF5."""

    variables = load_county_variables_for(source)
    download_variables = load_county_download_variables_for(source)
    out_path = county_weather_h5_path(
        config,
        source=source,
        year=selection.year,
        climate_model=selection.climate_model,
    )
    res_path = resource_path(source, selection.year, climate_model=selection.climate_model)
    weather_settings = config.settings.get("weather", {})
    overwrite = bool(isinstance(weather_settings, dict) and weather_settings.get("overwrite"))
    counties, gids = _read_county_centroids(config, source)
    row: dict[str, object] = {
        "region_code": config.region_code,
        "year": selection.year,
        "forecast_case": selection.forecast_case,
        "kind": "county_load_weather",
        "source": source,
        "hsds_profile": hsds_profile or "",
        "resource_path": res_path,
        "mapping_csv": str(_county_centroids_path(config)),
        "gids": len(gids),
        "variables": ",".join(variables),
        "download_variables": ",".join(download_variables),
        "status": "pending",
        "output_h5": str(out_path),
        "error": "",
    }
    if out_path.exists() and not overwrite and _complete_county_weather_h5(out_path, variables):
        row["status"] = "exists"
        return row

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(f"{out_path.stem}.tmp{out_path.suffix}")
    hsds_options = hsds_kwargs(config, api_key=api_key, profile_override=hsds_profile)
    handler_ref: dict[str, object] = {
        "handler": _open_resource(res_path, hsds_options),
        "res_path": res_path,
        "hsds_options": hsds_options,
        "name": f"county:{source}:{selection.year}",
    }
    try:
        raw_time_index = _retry_call(
            config,
            f"time_index:{res_path}",
            lambda: handler_ref["handler"].time_index,
            on_retry=lambda _attempt, _exc: _reopen_handler(handler_ref, str(handler_ref["name"])),
        )
        # County load-weather products are hourly, so keep top-of-hour rows for every source.
        time_index, time_selection = _time_index_and_selection_for_source(source, raw_time_index)
        time_strings = _time_strings(time_index)

        resolved = {}
        missing_variables: list[str] = []
        for out_key, candidates in variables.items():
            resolved_key = _try_resolve_key(
                config,
                handler_ref,
                candidates,
                gids,
                time_selection=time_selection,
            )
            if resolved_key is None:
                missing_variables.append(out_key)
            else:
                resolved[out_key] = resolved_key
        if missing_variables:
            raise ValueError(
                f"{source} {selection.year} is missing required county weather variable(s): "
                f"{', '.join(missing_variables)}. No fallback variables are written."
            )
        chunk = _chunk_size(config)
        with h5py.File(tmp_path, "w") as h5_file:
            h5_file.attrs["kind"] = "county_load_weather"
            h5_file.attrs["source"] = source
            h5_file.attrs["hsds_resource_path"] = res_path
            h5_file.attrs["climate_model"] = selection.climate_model or ""
            h5_file.create_dataset("time_utc", data=time_strings, dtype=h5py.string_dtype("utf-8"))
            h5_file.create_dataset(
                "county_fips",
                data=counties["county_fips"].to_numpy(),
                dtype=h5py.string_dtype("utf-8"),
            )
            h5_file.create_dataset("gids", data=gids, dtype="i8")
            h5_file.create_dataset("latitude", data=counties["latitude"].to_numpy(dtype=float), dtype="f8")
            h5_file.create_dataset("longitude", data=counties["longitude"].to_numpy(dtype=float), dtype="f8")
            for out_key in variables:
                h5_file.create_dataset(
                    out_key,
                    shape=(len(time_strings), len(gids)),
                    dtype="f4",
                    chunks=(min(len(time_strings), 8760), min(len(gids), max(chunk, 1))),
                    fillvalue=np.nan,
                    compression="gzip",
                    compression_opts=4,
                )

            chunk_total = max(1, (len(gids) + chunk - 1) // chunk)
            for chunk_index, start in enumerate(range(0, len(gids), chunk), start=1):
                end = min(start + chunk, len(gids))
                chunk_started = time.perf_counter()
                gid_chunk = gids[start:end]
                if progress_label:
                    print_chunk_start(
                        "county-weather",
                        progress_label,
                        chunk_index,
                        chunk_total,
                        start=start,
                        end=end,
                        total_points=len(gids),
                    )
                # Read one chunk of counties at a time so the H5 write stays memory-light.
                for out_key, resource_key in resolved.items():
                    values = _read_array_with_retry(
                        config,
                        handler_ref,
                        resource_key,
                        gid_chunk,
                        f"county:{source}:{resource_key}:{start}-{end}",
                        time_selection=time_selection,
                    )
                    h5_file[out_key][:, start:end] = np.asarray(values, dtype=np.float32)
                if progress_label:
                    print_chunk(
                        "county-weather",
                        progress_label,
                        chunk_index,
                        chunk_total,
                        start=start,
                        end=end,
                        total_points=len(gids),
                        elapsed_s=time.perf_counter() - chunk_started,
                    )
    finally:
        try:
            handler_ref["handler"].close()
        except Exception:
            pass

    tmp_path.replace(out_path)
    row["status"] = "ok"
    row["rows_written"] = len(time_strings)
    row["bytes"] = out_path.stat().st_size
    return row


def _weather_profile_setting(config: WxDataConfig, key: str) -> str | None:
    settings = config.settings.get("weather", {})
    settings = settings if isinstance(settings, dict) else {}
    value = settings.get(key)
    return str(value) if value else None


def county_weather_manifest_path(config: WxDataConfig) -> Path:
    if config.geography_type == "county_weather":
        return config.paths["manifests"] / "county_weather_manifest.csv"
    return config.paths["manifests"] / f"{config.region_code}_county_weather_manifest.csv"


def planned_county_weather_downloads(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
    hsds_profile: str | None = None,
) -> list[dict[str, object]]:
    """Return the county-weather files that a download command would touch."""

    weather_settings = config.settings.get("weather", {})
    weather_settings = weather_settings if isinstance(weather_settings, dict) else {}
    overwrite = bool(weather_settings.get("overwrite"))
    default_profile = (
        hsds_profile
        or _weather_profile_setting(config, "county_hsds_profile")
        or _weather_profile_setting(config, "hsds_profile")
        or "public"
    )

    rows: list[dict[str, object]] = []
    for selection in weather_selections(config):
        if years is not None and selection.year not in years:
            continue
        for source in load_weather_dataset_sources(selection.load_weather_source):
            variables = load_county_variables_for(source)
            download_variables = load_county_download_variables_for(source)
            output_h5 = county_weather_h5_path(
                config,
                source=source,
                year=selection.year,
                climate_model=selection.climate_model,
            )
            if output_h5.exists():
                if overwrite:
                    action = "overwrite"
                elif _complete_county_weather_h5(output_h5, variables):
                    action = "skip existing"
                else:
                    action = "repair partial"
            else:
                action = "download"
            rows.append(
                {
                    "year": selection.year,
                    "forecast_case": selection.forecast_case,
                    "source": source,
                    "climate_model": selection.climate_model or "",
                    "hsds_profile": hsds_profile
                    or selection.hsds_profile
                    or _weather_profile_setting(config, "county_hsds_profile")
                    or default_profile,
                    "resource_path": resource_path(
                        source,
                        selection.year,
                        climate_model=selection.climate_model,
                    ),
                    "variables": tuple(variables),
                    "download_variables": download_variables,
                    "action": action,
                    "file_format": "h5",
                    "expected_datasets": ("time_utc", "county_fips", *variables),
                    "output_file": output_h5.name,
                    "output_h5": str(output_h5),
                }
            )
    return rows


def download_county_weather(
    config: WxDataConfig,
    *,
    api_key: str | None = None,
    years: set[int] | None = None,
    hsds_profile: str | None = None,
) -> Path:
    """Download county-centroid load-weather HDF5 files."""

    profile = (
        hsds_profile
        or _weather_profile_setting(config, "county_hsds_profile")
        or _weather_profile_setting(config, "hsds_profile")
    )
    tasks: list[tuple[SourceSelection, str, str | None]] = []
    for selection in weather_selections(config):
        if years is not None and selection.year not in years:
            continue
        for source in load_weather_dataset_sources(selection.load_weather_source):
            source_profile = hsds_profile or selection.hsds_profile or profile
            tasks.append((selection, source, source_profile))

    rows: list[dict[str, object]] = []
    total = len(tasks)
    for index, (selection, source, source_profile) in enumerate(tasks, start=1):
        output_h5 = county_weather_h5_path(
            config,
            source=source,
            year=selection.year,
            climate_model=selection.climate_model,
        )
        res_path = resource_path(
            source,
            selection.year,
            climate_model=selection.climate_model,
        )
        download_variables = load_county_download_variables_for(source)
        label = f"{source} {selection.year}"
        print_file_start(
            "county-weather",
            index,
            total,
            label,
            profile=source_profile or "",
            reads=res_path,
            writes=output_h5,
            variables=download_variables,
        )
        file_started = time.perf_counter()
        try:
            row = download_county_weather_h5(
                config,
                selection=selection,
                source=source,
                api_key=api_key,
                hsds_profile=source_profile,
                progress_label=f"{index}/{total} {label}",
            )
        except Exception as exc:
            row = {
                "region_code": config.region_code,
                "year": selection.year,
                "forecast_case": selection.forecast_case,
                "kind": "county_load_weather",
                "source": source,
                "hsds_profile": source_profile or "",
                "resource_path": res_path,
                "mapping_csv": str(_county_centroids_path(config)),
                "gids": "",
                "variables": "",
                "download_variables": "",
                "status": "error",
                "output_h5": str(output_h5),
                "error": str(exc),
                }
        rows.append(row)
        print_file_done(
            "county-weather",
            index,
            total,
            row,
            elapsed_s=time.perf_counter() - file_started,
        )

    manifest = county_weather_manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"County weather download had {len(errors)} error(s). See {manifest}.")
    return manifest
