"""Renewable site-level weather downloads from HSDS."""

from __future__ import annotations

from dataclasses import dataclass
import time
from pathlib import Path

import h5py
import numpy as np
import pandas as pd

from wxdata.artifacts import regridded_points_relative_path, regridded_source_slug, weather_h5_path
from wxdata.config import WxDataConfig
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
from wxdata.miso import apply_miso_site_map
from wxdata.progress import print_chunk, print_chunk_start, print_file_done, print_file_start
from wxdata.resource_registry import resource_path
from wxdata.sources import SourceSelection, selections_for_year


WIND_VARIABLES = {
    "temperature_2m": ("temperature_2m",),
    "pressure_0m": ("pressure_0m",),
    "windspeed_100m": ("windspeed_100m",),
    "winddirection_100m": ("winddirection_100m",),
}
SOLAR_VARIABLES = {
    "dni": ("dni",),
    "dhi": ("dhi",),
    "ghi": ("ghi",),
    "air_temperature": ("air_temperature",),
    "wind_speed": ("wind_speed",),
}
SUP3RCC_SOLAR_VARIABLES = {
    "dni": ("dni",),
    "dhi": ("dhi",),
    "ghi": ("ghi",),
    "air_temperature": ("temperature_2m",),
    "wind_speed": ("windspeed_10m",),
}


@dataclass(frozen=True)
class RegriddedMapping:
    """Normalized resource point mapping used for HSDS extraction."""

    path: Path
    gids: np.ndarray
    nameplate_mw: np.ndarray
    frame: pd.DataFrame


def variables_for(kind: str, source: str) -> dict[str, tuple[str, ...]]:
    """Return variables written to site H5s and resource key candidates."""

    source_key = source.lower()
    if kind == "wind":
        if source_key not in {"wtk", "bchrrr", "sup3rcc", "sup3rcc_wind"}:
            raise ValueError(f"{source} cannot be used as a wind resource source.")
        return dict(WIND_VARIABLES)
    if kind == "solar":
        if source_key in {"sup3rcc", "sup3rcc_solar"}:
            return SUP3RCC_SOLAR_VARIABLES
        if source_key != "nsrdb":
            raise ValueError(f"{source} cannot be used as a solar resource source.")
        return SOLAR_VARIABLES
    raise ValueError(f"Unsupported weather kind: {kind}")


def download_variables_for(kind: str, source: str) -> tuple[str, ...]:
    """Return variables read directly from HSDS for site-weather downloads."""

    source_key = source.lower()
    if kind == "wind":
        variables_for(kind, source)
        return tuple(WIND_VARIABLES)
    if kind == "solar":
        variables_for(kind, source)
        if source_key in {"sup3rcc", "sup3rcc_solar"}:
            return ("dni", "dhi", "ghi", "temperature_2m", "windspeed_10m")
        return tuple(SOLAR_VARIABLES)
    raise ValueError(f"Unsupported weather kind: {kind}")


def regridded_mapping_path(
    config: WxDataConfig,
    source: str,
    selection: SourceSelection | None = None,
    *,
    kind: str | None = None,
) -> Path:
    """Return the canonical regridded resource-point CSV path."""

    climate_model = selection.climate_model if selection else None
    source_label = selection.source_label if selection else None
    if kind and str(source).strip().lower().startswith("sup3rcc") and not source_label:
        source_key = regridded_source_slug(source, climate_model)
        source_label = f"{kind}_{source_key.removeprefix('sup3rcc_')}"
    return (
        config.paths["inputs_root"]
        / "regridded_points"
        / regridded_points_relative_path(
            config,
            config.region_code,
            source,
            climate_model,
            source_label=source_label,
        )
    )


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


def _mapping_column_prefix(source: str, kind: str | None) -> str:
    """Return the prefix used by regridded-points columns."""

    if kind and source.lower().startswith("sup3rcc"):
        return f"{source}_{kind}"
    return source


def read_regridded_mapping(
    config: WxDataConfig,
    source: str,
    selection: SourceSelection | None = None,
    *,
    kind: str | None = None,
) -> RegriddedMapping:
    """Read and normalize a regridded resource-point CSV."""

    path = regridded_mapping_path(config, source, selection, kind=kind)
    if not path.exists():
        raise FileNotFoundError(
            f"Missing regridded mapping for {config.region_code} {source}: {path}. "
            "Run EIA-860 preprocessing and promote the checked CSVs into inputs/regridded_points."
        )

    frame = pd.read_csv(path)
    column_prefix = _mapping_column_prefix(source, kind)
    gid_col = _pick_column(
        frame,
        (
            f"{column_prefix}_gid",
            f"{source}_gid",
            "gid",
            "resource_gid",
            "hsds_gid",
            "sc_point_gid",
        ),
        required=True,
    )
    nameplate_col = _pick_column(
        frame,
        (
            f"{column_prefix}_nameplate",
            f"{column_prefix}_nameplate_mw",
            f"{source}_nameplate",
            f"{source}_nameplate_mw",
            "nameplate_mw",
            "nameplate",
            "capacity_mw",
            "capacity",
        ),
        required=False,
    )
    assert gid_col is not None
    gids = pd.to_numeric(frame[gid_col], errors="coerce")
    keep = gids.notna()
    frame = frame.loc[keep].copy()
    gids = gids.loc[keep].astype(int)
    frame = apply_miso_site_map(
        frame,
        config=config,
        source=source,
        selection=selection,
        gid_col=gid_col,
        kind=kind,
    )
    if nameplate_col:
        nameplate = pd.to_numeric(frame[nameplate_col], errors="coerce").fillna(0.0)
    else:
        nameplate = pd.Series(np.ones(len(frame)), index=frame.index)

    return RegriddedMapping(
        path=path,
        gids=gids.to_numpy(dtype=int),
        nameplate_mw=nameplate.to_numpy(dtype=float),
        frame=frame,
    )


def _complete_weather_h5(
    path: Path,
    variable_map: dict[str, tuple[str, ...]],
    *,
    mapping: RegriddedMapping | None = None,
    source: str | None = None,
    kind: str | None = None,
) -> bool:
    if not path.exists():
        return False
    try:
        with h5py.File(path, "r") as h5_file:
            required = {"time_utc", "gids", "nameplate_mw", *variable_map.keys()}
            if not required.issubset(set(h5_file.keys())):
                return False
            if mapping is not None and source is not None:
                return _h5_matches_regridded_mapping(h5_file, mapping, source=source, kind=kind)
            return True
    except OSError:
        return False


def _h5_matches_regridded_mapping(
    h5_file: h5py.File,
    mapping: RegriddedMapping,
    *,
    source: str,
    kind: str | None,
) -> bool:
    """Return whether an existing site-weather H5 matches the selected static mapping."""

    if "gids" not in h5_file or "nameplate_mw" not in h5_file:
        return False
    if not np.array_equal(np.asarray(h5_file["gids"][:], dtype="int64"), mapping.gids.astype("int64")):
        return False
    if not np.allclose(
        np.asarray(h5_file["nameplate_mw"][:], dtype=float),
        mapping.nameplate_mw.astype(float),
        rtol=0.0,
        atol=1e-3,
    ):
        return False
    meta = _mapping_meta_frame(mapping, source, kind=kind)
    for key in ("latitude", "longitude"):
        if key not in h5_file or key not in meta:
            continue
        expected = pd.to_numeric(meta[key], errors="coerce").to_numpy(dtype=float)
        if np.isnan(expected).all():
            continue
        observed = np.asarray(h5_file[key][:], dtype=float)
        if not np.allclose(observed, expected, rtol=0.0, atol=1e-5, equal_nan=True):
            return False
    return True


def _read_meta(
    config: WxDataConfig,
    handler_ref: dict[str, object],
    mapping: RegriddedMapping,
    *,
    source: str,
    kind: str | None = None,
) -> pd.DataFrame:
    """Read site metadata, preferring columns already in the mapping CSV."""

    mapping_meta = _mapping_meta_frame(mapping, source, kind=kind)
    if not mapping_meta[["latitude", "longitude", "timezone", "elevation"]].isna().any().any():
        return mapping_meta

    try:
        def do_read():
            return handler_ref["handler"]["meta", mapping.gids]

        def on_retry(_attempt: int, _exc: Exception):
            _reopen_handler(handler_ref, str(handler_ref.get("name", "handler")))

        meta = _retry_call(config, f"meta:{mapping.path.name}", do_read, on_retry=on_retry)
        if isinstance(meta, pd.DataFrame):
            hsds_meta = meta.reset_index()
            for column in ("latitude", "longitude", "timezone", "elevation"):
                if column in mapping_meta.columns:
                    hsds_meta[column] = mapping_meta[column].combine_first(hsds_meta.get(column))
            return hsds_meta
    except Exception:
        pass

    return mapping_meta


def _mapping_meta_frame(
    mapping: RegriddedMapping,
    source: str,
    *,
    kind: str | None = None,
) -> pd.DataFrame:
    """Build reV metadata from the regridded-points CSV when possible."""

    column_prefix = _mapping_column_prefix(source, kind)
    meta = pd.DataFrame({"gid": mapping.gids})
    for output, candidates in {
        "latitude": (f"{column_prefix}_latitude", f"{column_prefix}_lat", f"{source}_latitude", f"{source}_lat", "latitude", "lat"),
        "longitude": (f"{column_prefix}_longitude", f"{column_prefix}_lon", f"{source}_longitude", f"{source}_lon", "longitude", "lon"),
        "timezone": (f"{column_prefix}_timezone", f"{column_prefix}_tz", f"{source}_timezone", f"{source}_tz", "timezone", "tz"),
        "elevation": (f"{column_prefix}_elevation", f"{source}_elevation", "elevation"),
    }.items():
        column = _pick_column(mapping.frame, candidates, required=False)
        meta[output] = mapping.frame[column].to_numpy() if column else np.nan
    return meta


def _write_meta_datasets(h5_file: h5py.File, meta: pd.DataFrame, n_sites: int) -> None:
    for key in ("latitude", "longitude", "timezone", "elevation"):
        if key not in meta.columns:
            values = np.full(n_sites, np.nan)
        else:
            values = pd.to_numeric(meta[key], errors="coerce").to_numpy(dtype=float)
        h5_file.create_dataset(key, data=values, dtype="f8")


def _write_mapping_meta_datasets(h5_file: h5py.File, mapping: RegriddedMapping) -> None:
    """Carry regridded point metadata needed by CF weighting into site-weather H5."""

    frame = mapping.frame.reset_index(drop=True)
    candidates = {
        "county_fips": ("county_fips", "county_FIPS", "county_FIPS_Code"),
        "ba_code": ("ba_code", "BA_Code", "Balancing Authority Code"),
        "ba_number": ("ba_number", "BA_Number"),
        "miso_lrz": ("miso_lrz",),
        "state_fips": ("state_fips", "state_FIPS"),
        "state_name": ("state_name", "state"),
        "country": ("country",),
        "offshore": ("offshore",),
        "domain_flag": ("domain_flag",),
    }
    for output, names in candidates.items():
        column = _pick_column(frame, names, required=False)
        if column is None or output in h5_file:
            continue
        series = frame[column]
        if output in {"offshore", "domain_flag"}:
            values = pd.to_numeric(series, errors="coerce").fillna(0).to_numpy(dtype=np.int8)
            h5_file.create_dataset(output, data=values, dtype="i1")
        else:
            values = series.fillna("").astype(str).to_numpy()
            h5_file.create_dataset(output, data=values, dtype=h5py.string_dtype("utf-8"))


def _write_empty_weather_h5(
    path: Path,
    *,
    config: WxDataConfig,
    selection: SourceSelection,
    kind: str,
    source: str,
    res_path: str,
    time_strings: np.ndarray,
    variable_map: dict[str, tuple[str, ...]],
    mapping: RegriddedMapping,
) -> None:
    """Write a valid site-weather H5 for a region with no installed sites."""

    with h5py.File(path, "w") as h5_file:
        h5_file.attrs["region_code"] = config.region_code
        h5_file.attrs["forecast_case"] = selection.forecast_case
        h5_file.attrs["kind"] = kind
        h5_file.attrs["source"] = source
        h5_file.attrs["hsds_resource_path"] = res_path
        h5_file.attrs["climate_model"] = selection.climate_model or ""
        h5_file.attrs["no_sites"] = True
        h5_file.create_dataset(
            "time_utc",
            data=time_strings,
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=mapping.gids, dtype="i8")
        h5_file.create_dataset("nameplate_mw", data=mapping.nameplate_mw, dtype="f8")
        _write_meta_datasets(h5_file, pd.DataFrame(), 0)
        _write_mapping_meta_datasets(h5_file, mapping)
        for out_key in variable_map:
            h5_file.create_dataset(out_key, shape=(len(time_strings), 0), dtype="f4")


def download_site_weather_h5(
    config: WxDataConfig,
    *,
    selection: SourceSelection,
    kind: str,
    source: str,
    api_key: str | None = None,
    hsds_profile: str | None = None,
    progress_label: str | None = None,
) -> dict[str, object]:
    """Extract one wind/solar weather HDF5 file from HSDS."""

    mapping = read_regridded_mapping(config, source, selection, kind=kind)
    out_path = weather_h5_path(
        config,
        kind=kind,
        source=source,
        year=selection.year,
        climate_model=selection.climate_model,
    )
    res_path = resource_path(source, selection.year, climate_model=selection.climate_model)
    variable_map = variables_for(kind, source)
    download_variables = download_variables_for(kind, source)
    weather_settings = config.settings.get("weather", {})
    overwrite = bool(isinstance(weather_settings, dict) and weather_settings.get("overwrite"))

    row: dict[str, object] = {
        "region_code": config.region_code,
        "year": selection.year,
        "forecast_case": selection.forecast_case,
        "kind": kind,
        "source": source,
        "hsds_profile": hsds_profile or "",
        "resource_path": res_path,
        "mapping_csv": str(mapping.path),
        "gids": len(mapping.gids),
        "variables": ",".join(variable_map),
        "download_variables": ",".join(download_variables),
        "status": "pending",
        "output_h5": str(out_path),
        "error": "",
    }
    if out_path.exists() and not overwrite:
        if _complete_weather_h5(out_path, variable_map, mapping=mapping, source=source, kind=kind):
            row["status"] = "exists"
            return row
        row["status"] = "repairing_partial"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(f"{out_path.stem}.tmp{out_path.suffix}")
    hsds_options = hsds_kwargs(config, api_key=api_key, profile_override=hsds_profile)
    handler_ref: dict[str, object] = {
        "handler": _open_resource(res_path, hsds_options),
        "res_path": res_path,
        "hsds_options": hsds_options,
        "name": f"{kind}:{source}:{selection.year}",
    }
    try:
        raw_time_index = _retry_call(
            config,
            f"time_index:{res_path}",
            lambda: handler_ref["handler"].time_index,
            on_retry=lambda _attempt, _exc: _reopen_handler(handler_ref, str(handler_ref["name"])),
        )
        # Archived renewable CF products are hourly, so keep top-of-hour rows for every source.
        time_index, time_selection = _time_index_and_selection_for_source(source, raw_time_index)
        time_strings = _time_strings(time_index)
        if len(mapping.gids) == 0:
            # Keep an empty H5 so downstream stages know the BA/source was intentionally checked.
            _write_empty_weather_h5(
                tmp_path,
                config=config,
                selection=selection,
                kind=kind,
                source=source,
                res_path=res_path,
                time_strings=time_strings,
                variable_map=variable_map,
                mapping=mapping,
            )
            tmp_path.replace(out_path)
            row["status"] = "no_sites"
            row["rows_written"] = len(time_strings)
            row["bytes"] = out_path.stat().st_size
            return row
        resolved = {
            out_key: _resolve_key(
                config,
                handler_ref,
                candidates,
                mapping.gids,
                time_selection=time_selection,
            )
            for out_key, candidates in variable_map.items()
        }
        meta = _read_meta(config, handler_ref, mapping, source=source, kind=kind)
        chunk = _chunk_size(config)
        with h5py.File(tmp_path, "w") as h5_file:
            h5_file.attrs["region_code"] = config.region_code
            h5_file.attrs["forecast_case"] = selection.forecast_case
            h5_file.attrs["kind"] = kind
            h5_file.attrs["source"] = source
            h5_file.attrs["hsds_resource_path"] = res_path
            h5_file.attrs["climate_model"] = selection.climate_model or ""
            h5_file.create_dataset(
                "time_utc",
                data=time_strings,
                dtype=h5py.string_dtype("utf-8"),
            )
            h5_file.create_dataset("gids", data=mapping.gids, dtype="i8")
            h5_file.create_dataset("nameplate_mw", data=mapping.nameplate_mw, dtype="f8")
            _write_meta_datasets(h5_file, meta, len(mapping.gids))
            _write_mapping_meta_datasets(h5_file, mapping)
            for out_key in resolved:
                h5_file.create_dataset(
                    out_key,
                    shape=(len(time_strings), len(mapping.gids)),
                    dtype="f4",
                    chunks=(min(len(time_strings), 8760), min(len(mapping.gids), max(chunk, 1))),
                )

            chunk_total = max(1, (len(mapping.gids) + chunk - 1) // chunk)
            for chunk_index, start in enumerate(range(0, len(mapping.gids), chunk), start=1):
                end = min(start + chunk, len(mapping.gids))
                chunk_started = time.perf_counter()
                gid_chunk = mapping.gids[start:end]
                if progress_label:
                    print_chunk_start(
                        "site-weather",
                        progress_label,
                        chunk_index,
                        chunk_total,
                        start=start,
                        end=end,
                        total_points=len(mapping.gids),
                    )
                for out_key, resource_key in resolved.items():
                    h5_file[out_key][:, start:end] = np.asarray(
                        _read_array_with_retry(
                            config,
                            handler_ref,
                            resource_key,
                            gid_chunk,
                            f"{kind}:{source}:{resource_key}:{start}-{end}",
                            time_selection=time_selection,
                        ),
                        dtype=np.float32,
                    )
                if progress_label:
                    print_chunk(
                        "site-weather",
                        progress_label,
                        chunk_index,
                        chunk_total,
                        start=start,
                        end=end,
                        total_points=len(mapping.gids),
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


def site_weather_manifest_path(config: WxDataConfig) -> Path:
    return config.paths["manifests"] / f"{config.region_code}_site_weather_manifest.csv"


def _site_weather_configs(config: WxDataConfig) -> list[WxDataConfig]:
    # Site-weather H5 files are canonical at the configured BA level. MISO
    # subregions are derived later from the total MISO H5 metadata.
    return [config]


def planned_site_weather_downloads(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
    hsds_profile: str | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    """Return the site-weather files that a download command would touch."""

    weather_settings = config.settings.get("weather", {})
    weather_settings = weather_settings if isinstance(weather_settings, dict) else {}
    overwrite = bool(weather_settings.get("overwrite"))
    profile = (
        hsds_profile
        or _weather_profile_setting(config, "site_hsds_profile")
        or _weather_profile_setting(config, "renewables_hsds_profile")
        or _weather_profile_setting(config, "hsds_profile")
        or "public"
    )

    rows: list[dict[str, object]] = []
    for target_config in _site_weather_configs(config):
        for year in config.target_years:
            if years is not None and year not in years:
                continue
            for selection in selections_for_year(config.source_windows, year):
                for kind, source in (("wind", selection.wind_source), ("solar", selection.solar_source)):
                    if kinds is not None and kind not in kinds:
                        continue
                    variable_map = variables_for(kind, source)
                    download_variables = download_variables_for(kind, source)
                    output_h5 = weather_h5_path(
                        target_config,
                        kind=kind,
                        source=source,
                        year=selection.year,
                        climate_model=selection.climate_model,
                    )
                    mapping_path = regridded_mapping_path(
                        target_config,
                        source,
                        selection,
                        kind=kind,
                    )
                    mapping = None
                    gids: int | str = ""
                    mapping_status = "missing"
                    if mapping_path.exists():
                        mapping = read_regridded_mapping(
                            target_config,
                            source,
                            selection,
                            kind=kind,
                        )
                        gids = len(mapping.gids)
                        mapping_status = "ok"
                    if output_h5.exists():
                        if overwrite:
                            action = "overwrite"
                        elif _complete_weather_h5(output_h5, variable_map, mapping=mapping, source=source, kind=kind):
                            action = "skip existing"
                        else:
                            action = "repair partial"
                    else:
                        action = "download"
                    rows.append(
                        {
                            "region_code": target_config.region_code,
                            "year": selection.year,
                            "forecast_case": selection.forecast_case,
                            "kind": kind,
                            "source": source,
                            "climate_model": selection.climate_model or "",
                            "hsds_profile": profile,
                            "resource_path": resource_path(
                                source,
                                selection.year,
                                climate_model=selection.climate_model,
                            ),
                            "mapping_csv": str(mapping_path),
                            "mapping_status": mapping_status,
                            "gids": gids,
                            "variables": tuple(variable_map),
                            "download_variables": download_variables,
                            "action": action,
                            "file_format": "h5",
                            "expected_datasets": (
                                "time_utc",
                                "gids",
                                "nameplate_mw",
                                *tuple(variable_map.keys()),
                            ),
                            "output_file": output_h5.name,
                            "output_h5": str(output_h5),
                        }
                    )
    return rows


def download_site_weather(
    config: WxDataConfig,
    *,
    api_key: str | None = None,
    years: set[int] | None = None,
    hsds_profile: str | None = None,
    kinds: set[str] | None = None,
) -> Path:
    """Download configured wind/solar site-weather HDF5 files."""

    profile = (
        hsds_profile
        or _weather_profile_setting(config, "site_hsds_profile")
        or _weather_profile_setting(config, "renewables_hsds_profile")
        or _weather_profile_setting(config, "hsds_profile")
    )
    tasks: list[tuple[WxDataConfig, SourceSelection, str, str]] = []
    for target_config in _site_weather_configs(config):
        for year in config.target_years:
            if years is not None and year not in years:
                continue
            for selection in selections_for_year(config.source_windows, year):
                for kind, source in (("wind", selection.wind_source), ("solar", selection.solar_source)):
                    if kinds is not None and kind not in kinds:
                        continue
                    tasks.append((target_config, selection, kind, source))

    rows: list[dict[str, object]] = []
    total = len(tasks)
    for index, (target_config, selection, kind, source) in enumerate(tasks, start=1):
        output_h5 = weather_h5_path(
            target_config,
            kind=kind,
            source=source,
            year=selection.year,
            climate_model=selection.climate_model,
        )
        res_path = resource_path(
            source,
            selection.year,
            climate_model=selection.climate_model,
        )
        download_variables = download_variables_for(kind, source)
        label = f"{target_config.region_code} {kind} {source} {selection.year}"
        print_file_start(
            "site-weather",
            index,
            total,
            label,
            profile=profile or "",
            reads=res_path,
            writes=output_h5,
            variables=download_variables,
        )
        file_started = time.perf_counter()
        try:
            row = download_site_weather_h5(
                target_config,
                selection=selection,
                kind=kind,
                source=source,
                api_key=api_key,
                hsds_profile=profile,
                progress_label=f"{index}/{total} {label}",
            )
        except Exception as exc:
            row = {
                "region_code": target_config.region_code,
                "year": selection.year,
                "forecast_case": selection.forecast_case,
                "kind": kind,
                "source": source,
                "hsds_profile": profile or "",
                "resource_path": res_path,
                "mapping_csv": str(
                    regridded_mapping_path(target_config, source, selection, kind=kind)
                ),
                "gids": "",
                "variables": "",
                "download_variables": "",
                "status": "error",
                "output_h5": str(output_h5),
                "error": str(exc),
            }
        rows.append(row)
        print_file_done(
            "site-weather",
            index,
            total,
            row,
            elapsed_s=time.perf_counter() - file_started,
        )

    manifest = site_weather_manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Site weather download had {len(errors)} error(s). See {manifest}.")
    return manifest

