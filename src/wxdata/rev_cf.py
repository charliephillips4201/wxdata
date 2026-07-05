"""Site-level wind and solar capacity-factor calculation with reV."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import h5py
import numpy as np
import pandas as pd

from wxdata.artifacts import DEFAULT_SAM_FILES, site_cf_h5_path, weather_h5_path
from wxdata.config import WxDataConfig, resolve_config_path
from wxdata.progress import format_duration, print_file_done, print_file_start
from wxdata.sources import SourceSelection, selections_for_year


def _decode_time(values: np.ndarray) -> list[str]:
    return [value.decode() if isinstance(value, bytes) else str(value) for value in values]


def _time_index(h5_file: h5py.File) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(_decode_time(h5_file["time_utc"][:]), utc=True))


def _time_mask_for_kind(h5_file: h5py.File, kind: str) -> np.ndarray:
    time_index = _time_index(h5_file)
    keep = ~((time_index.month == 2) & (time_index.day == 29))
    if kind == "solar":
        keep = keep & (time_index.minute == 0)
    return np.asarray(keep, dtype=bool)


def _to_celsius(temp: np.ndarray) -> np.ndarray:
    temp = np.asarray(temp, dtype=np.float32)
    return temp - 273.15 if np.nanmedian(temp) > 150 else temp


def _to_atm(pressure: np.ndarray) -> np.ndarray:
    pressure = np.asarray(pressure, dtype=np.float32)
    median = np.nanmedian(pressure)
    if median > 2000:
        pressure = pressure / 100.0
        median = np.nanmedian(pressure)
    if median > 2:
        pressure = pressure / 1013.25
    return pressure


def _load_sam_inputs(config: WxDataConfig, path: str | Path | None) -> dict[str, Any] | None:
    if not path:
        return None
    sam_path = resolve_config_path(config, path)
    if not sam_path.exists():
        raise FileNotFoundError(f"Missing SAM config: {sam_path}")
    with sam_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"SAM config must be a JSON object: {sam_path}")
    return data


def _sam_dataset_name(path: str | Path | None, kind: str) -> str:
    if not path:
        return f"{kind}_cf"
    sam_path = Path(path).expanduser()
    return sam_path.stem or f"{kind}_cf"


def _meta_series(h5_file: h5py.File, site: int) -> pd.Series:
    def read(key: str, default: float) -> float:
        if key not in h5_file:
            return default
        value = float(np.asarray(h5_file[key][site], dtype=np.float32))
        return default if np.isnan(value) else value

    return pd.Series(
        {
            "latitude": read("latitude", 0.0),
            "longitude": read("longitude", 0.0),
            "timezone": int(read("timezone", 0.0)),
            "elevation": read("elevation", 0.0),
        }
    )


def _progress_interval(n_sites: int) -> int:
    """Print often enough to reassure humans, without flooding the console."""

    if n_sites <= 20:
        return 1
    if n_sites <= 100:
        return 10
    return 25


def _print_site_progress(
    *,
    kind: str,
    label: str,
    site: int,
    n_sites: int,
    started: float,
) -> None:
    elapsed = time.perf_counter() - started
    print(
        f"[site-cf] {label}: {kind} site {site}/{n_sites} "
        f"elapsed={format_duration(elapsed)}",
        flush=True,
    )


def _rev_wind_cf(
    h5_file: h5py.File,
    sam_inputs: dict[str, Any],
    *,
    progress_label: str | None = None,
) -> np.ndarray:
    from reV.SAM.generation import WindPower

    full_time_index = _time_index(h5_file)
    keep = _time_mask_for_kind(h5_file, "wind")
    time_index = full_time_index[keep]
    out = []
    n_sites = int(h5_file["gids"].shape[0])
    interval = _progress_interval(n_sites)
    started = time.perf_counter()
    for site in range(n_sites):
        resource = pd.DataFrame(
            {
                "windspeed": np.asarray(h5_file["windspeed_100m"][:, site], dtype=np.float32)[keep],
                "winddirection": np.asarray(h5_file["winddirection_100m"][:, site], dtype=np.float32)[keep],
                "temperature": _to_celsius(h5_file["temperature_2m"][:, site])[keep],
                "pressure": _to_atm(h5_file["pressure_0m"][:, site])[keep],
            },
            index=time_index,
        )
        sim = WindPower(
            resource=resource,
            meta=_meta_series(h5_file, site),
            sam_sys_inputs=sam_inputs,
            output_request=["cf_profile"],
        )
        sim.run()
        out.append(np.asarray(sim.outputs["cf_profile"], dtype=np.float32))
        if progress_label and ((site + 1) == 1 or (site + 1) % interval == 0 or (site + 1) == n_sites):
            _print_site_progress(
                kind="wind",
                label=progress_label,
                site=site + 1,
                n_sites=n_sites,
                started=started,
            )
    min_len = min(len(time_index), *(len(arr) for arr in out))
    return np.column_stack([arr[:min_len] for arr in out])


def _rev_solar_cf(
    h5_file: h5py.File,
    sam_inputs: dict[str, Any],
    *,
    progress_label: str | None = None,
) -> np.ndarray:
    from reV.SAM.generation import PvWattsv8

    full_time_index = _time_index(h5_file)
    keep = _time_mask_for_kind(h5_file, "solar")
    time_index = full_time_index[keep]
    out = []
    n_sites = int(h5_file["gids"].shape[0])
    interval = _progress_interval(n_sites)
    started = time.perf_counter()
    for site in range(n_sites):
        resource = pd.DataFrame(
            {
                "dni": np.asarray(h5_file["dni"][:, site], dtype=np.float32)[keep],
                "dhi": np.asarray(h5_file["dhi"][:, site], dtype=np.float32)[keep],
                "ghi": np.asarray(h5_file["ghi"][:, site], dtype=np.float32)[keep],
                "wind_speed": np.asarray(h5_file["wind_speed"][:, site], dtype=np.float32)[keep],
                "air_temperature": _to_celsius(h5_file["air_temperature"][:, site])[keep],
            },
            index=time_index,
        )
        sim = PvWattsv8(
            resource=resource,
            meta=_meta_series(h5_file, site),
            sam_sys_inputs=sam_inputs,
            output_request=["cf_profile"],
        )
        sim.run()
        out.append(np.asarray(sim.outputs["cf_profile"], dtype=np.float32))
        if progress_label and ((site + 1) == 1 or (site + 1) % interval == 0 or (site + 1) == n_sites):
            _print_site_progress(
                kind="solar",
                label=progress_label,
                site=site + 1,
                n_sites=n_sites,
                started=started,
            )
    min_len = min(len(time_index), *(len(arr) for arr in out))
    return np.column_stack([arr[:min_len] for arr in out])


def _copy_meta_to_cf_h5(source_h5: h5py.File, target_h5: h5py.File, *, time_mask: np.ndarray) -> None:
    for key in (
        "time_utc",
        "gids",
        "latitude",
        "longitude",
        "timezone",
        "elevation",
        "county_fips",
        "nameplate_mw",
        "state_fips",
        "state_name",
        "country",
        "offshore",
        "domain_flag",
        "ba_code",
        "ba_number",
        "miso_lrz",
    ):
        if key in source_h5 and key not in target_h5:
            data = source_h5[key][:]
            if key == "time_utc":
                data = data[time_mask]
            target_h5.create_dataset(key, data=data)


def _site_cf_matrix(
    h5_file: h5py.File,
    *,
    kind: str,
    sam_inputs: dict[str, Any] | None,
    progress_label: str | None = None,
) -> np.ndarray:
    cf_key = f"{kind}_cf"
    if cf_key in h5_file:
        matrix = np.asarray(h5_file[cf_key][:], dtype=float)
        mask = _time_mask_for_kind(h5_file, kind)
        return matrix[mask] if matrix.ndim == 1 else matrix[mask, :]
    if "gids" in h5_file and h5_file["gids"].shape[0] == 0:
        n_times = int(_time_mask_for_kind(h5_file, kind).sum()) if "time_utc" in h5_file else 0
        return np.zeros((n_times, 0), dtype=float)
    if sam_inputs is not None and kind == "wind":
        return _rev_wind_cf(h5_file, sam_inputs, progress_label=progress_label)
    if sam_inputs is not None and kind == "solar":
        return _rev_solar_cf(h5_file, sam_inputs, progress_label=progress_label)
    raise RuntimeError(
        f"Weather H5 does not contain {cf_key}. Configure renewables.{kind}_sam_file "
        "for reV/PySAM calculation."
    )


def _complete_site_cf_h5(path: Path, dataset_name: str, *, weather_path: Path | None = None) -> bool:
    if not path.exists():
        return False
    if weather_path is not None and not weather_path.exists():
        return False
    try:
        with h5py.File(path, "r") as h5_file:
            required = {"time_utc", "gids", "nameplate_mw", dataset_name}
            if not required.issubset(h5_file.keys()):
                return False
            if weather_path is not None and not _site_cf_matches_weather_h5(h5_file, weather_path):
                return False
            time_index = _time_index(h5_file)
            return not bool(((time_index.month == 2) & (time_index.day == 29)).any())
    except OSError:
        return False


def _site_cf_matches_weather_h5(cf_h5: h5py.File, weather_path: Path) -> bool:
    """Return whether an existing site-CF H5 still matches its source weather H5."""

    try:
        with h5py.File(weather_path, "r") as weather_h5:
            for key in ("gids", "nameplate_mw", "latitude", "longitude"):
                if key not in weather_h5 or key not in cf_h5:
                    continue
                weather_values = np.asarray(weather_h5[key][:])
                cf_values = np.asarray(cf_h5[key][:])
                if np.issubdtype(weather_values.dtype, np.number) and np.issubdtype(cf_values.dtype, np.number):
                    if not np.allclose(cf_values.astype(float), weather_values.astype(float), rtol=0.0, atol=1e-5, equal_nan=True):
                        return False
                elif not np.array_equal(cf_values, weather_values):
                    return False
    except OSError:
        return False
    return True


def _site_cf_summary(path: Path, dataset_name: str) -> dict[str, object]:
    """Return compact H5 shape details for terminal/manifests."""

    if not path.exists():
        return {}
    try:
        with h5py.File(path, "r") as h5_file:
            shape = h5_file[dataset_name].shape if dataset_name in h5_file else ()
            if len(shape) == 2:
                return {"rows_written": int(shape[0]), "gids": int(shape[1])}
    except OSError:
        return {}
    return {}


def write_site_cf_h5(
    weather_path: Path,
    cf_path: Path,
    *,
    kind: str,
    dataset_name: str,
    sam_inputs: dict[str, Any] | None,
    progress_label: str | None = None,
) -> Path:
    """Compute or copy site-level CF and write the canonical CF H5."""

    if not weather_path.exists():
        raise FileNotFoundError(f"Missing weather H5: {weather_path}")
    cf_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cf_path.with_name(f"{cf_path.stem}.tmp{cf_path.suffix}")
    with h5py.File(weather_path, "r") as weather_h5:
        n_sites = int(weather_h5["gids"].shape[0]) if "gids" in weather_h5 else 0
        n_times = int(weather_h5["time_utc"].shape[0]) if "time_utc" in weather_h5 else 0
        if progress_label:
            print(
                f"[site-cf] {progress_label}: opened weather H5 "
                f"sites={n_sites:,} timesteps={n_times:,}",
                flush=True,
            )
        cf_matrix = _site_cf_matrix(
            weather_h5,
            kind=kind,
            sam_inputs=sam_inputs,
            progress_label=progress_label,
        )
        with h5py.File(tmp_path, "w") as cf_h5:
            cf_h5.attrs["kind"] = kind
            cf_h5.attrs["weather_h5"] = str(weather_path)
            cf_h5.attrs["cf_dataset"] = dataset_name
            _copy_meta_to_cf_h5(weather_h5, cf_h5, time_mask=_time_mask_for_kind(weather_h5, kind))
            cf_h5.create_dataset(
                dataset_name,
                data=np.asarray(cf_matrix, dtype=np.float32),
                dtype="f4",
                compression="gzip",
                compression_opts=4,
            )
    tmp_path.replace(cf_path)
    return cf_path


def _renewable_settings(config: WxDataConfig) -> dict[str, Any]:
    settings = config.settings.get("renewables", {})
    return settings if isinstance(settings, dict) else {}


def site_cf_manifest_path(config: WxDataConfig) -> Path:
    return config.paths["manifests"] / f"{config.region_code}_site_cf_manifest.csv"


def _site_cf_configs(config: WxDataConfig) -> list[WxDataConfig]:
    # Site-CF H5 files are canonical at the configured BA level. MISO
    # subregion CF CSVs are derived from the total MISO H5.
    return [config]


def planned_site_cf(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    """Return the site-CF files that a compute command would touch."""

    settings = _renewable_settings(config)
    sam_files = {
        "wind": settings.get("wind_sam_file", DEFAULT_SAM_FILES["wind"]),
        "solar": settings.get("solar_sam_file", DEFAULT_SAM_FILES["solar"]),
    }
    rows: list[dict[str, object]] = []
    for target_config in _site_cf_configs(config):
        for year in config.target_years:
            if years is not None and year not in years:
                continue
            for selection in selections_for_year(config.source_windows, year):
                for kind, source in (("wind", selection.wind_source), ("solar", selection.solar_source)):
                    if kinds is not None and kind not in kinds:
                        continue
                    dataset_name = _sam_dataset_name(sam_files[kind], kind)
                    weather_path = weather_h5_path(
                        target_config,
                        kind=kind,
                        source=source,
                        year=selection.year,
                        climate_model=selection.climate_model,
                    )
                    cf_path = site_cf_h5_path(target_config, selection, kind=kind, source=source)
                    if _complete_site_cf_h5(cf_path, dataset_name, weather_path=weather_path):
                        action = "skip existing"
                    elif not weather_path.exists():
                        action = "missing weather"
                    else:
                        action = "compute"
                    rows.append(
                        {
                            "region_code": target_config.region_code,
                            "year": selection.year,
                            "forecast_case": selection.forecast_case,
                            "kind": kind,
                            "source": source,
                            "sam_file": str(resolve_config_path(target_config, sam_files[kind])),
                            "cf_dataset": dataset_name,
                            "action": action,
                            "input_h5": str(weather_path),
                            "output_h5": str(cf_path),
                            "file_format": "h5",
                            "expected_datasets": (
                                "time_utc",
                                "gids",
                                "nameplate_mw",
                                dataset_name,
                            ),
                            "output_file": cf_path.name,
                        }
                    )
    return rows


def compute_site_cf_for_selection(
    config: WxDataConfig,
    selection: SourceSelection,
    *,
    kinds: set[str] | None = None,
    task_start_index: int = 1,
    task_total: int | None = None,
) -> list[dict[str, object]]:
    settings = _renewable_settings(config)
    sam_files = {
        "wind": settings.get("wind_sam_file", DEFAULT_SAM_FILES["wind"]),
        "solar": settings.get("solar_sam_file", DEFAULT_SAM_FILES["solar"]),
    }
    sam_inputs = {
        kind: _load_sam_inputs(config, path)
        for kind, path in sam_files.items()
    }
    rows: list[dict[str, object]] = []
    task_index = task_start_index
    for kind, source in (("wind", selection.wind_source), ("solar", selection.solar_source)):
        if kinds is not None and kind not in kinds:
            continue
        dataset_name = _sam_dataset_name(sam_files[kind], kind)
        sam_path = resolve_config_path(config, sam_files[kind])
        cf_path = site_cf_h5_path(config, selection, kind=kind, source=source)
        weather_path = weather_h5_path(
            config,
            kind=kind,
            source=source,
            year=selection.year,
            climate_model=selection.climate_model,
        )
        row: dict[str, object] = {
            "region_code": config.region_code,
            "year": selection.year,
            "forecast_case": selection.forecast_case,
            "kind": kind,
            "source": source,
            "input_h5": str(weather_path),
            "output_h5": str(cf_path),
            "sam_file": str(sam_path),
            "cf_dataset": dataset_name,
            "status": "pending",
            "error": "",
        }
        label = f"{config.region_code} {selection.year} {source} {kind}"
        total = task_total or task_index
        started = time.perf_counter()
        try:
            if _complete_site_cf_h5(cf_path, dataset_name, weather_path=weather_path):
                row["status"] = "exists"
                print(
                    f"[site-cf] {task_index}/{total} EXISTS {label} "
                    f"dataset={dataset_name} output={cf_path}",
                    flush=True,
                )
            else:
                print_file_start(
                    "site-cf",
                    task_index,
                    total,
                    f"{label} dataset={dataset_name}",
                    profile="reV",
                    reads=str(weather_path),
                    writes=cf_path,
                    variables=dataset_name,
                )
                print(f"[site-cf]   SAM JSON: {sam_path}", flush=True)
                write_site_cf_h5(
                    weather_path,
                    cf_path,
                    kind=kind,
                    dataset_name=dataset_name,
                    sam_inputs=sam_inputs[kind],
                    progress_label=label,
                )
                row["status"] = "ok"
            row["bytes"] = cf_path.stat().st_size if cf_path.exists() else ""
        except Exception as exc:
            row["status"] = "error"
            row["error"] = str(exc)
        row.update(_site_cf_summary(cf_path, dataset_name))
        print_file_done(
            "site-cf",
            task_index,
            total,
            row,
            elapsed_s=time.perf_counter() - started,
        )
        rows.append(row)
        task_index += 1
    return rows


def compute_site_cf(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> Path:
    """Compute site-level CF HDF5 files for all configured source selections."""

    rows: list[dict[str, object]] = []
    task_total = len(planned_site_cf(config, years=years, kinds=kinds))
    task_index = 1
    stage_started = time.perf_counter()
    print(
        f"[site-cf] planned tasks={task_total} "
        f"years={min(years) if years else min(config.target_years)}-"
        f"{max(years) if years else max(config.target_years)} "
        f"kinds={', '.join(sorted(kinds)) if kinds else 'wind, solar'}",
        flush=True,
    )
    for target_config in _site_cf_configs(config):
        for year in config.target_years:
            if years is not None and year not in years:
                continue
            for selection in selections_for_year(config.source_windows, year):
                written_rows = compute_site_cf_for_selection(
                    target_config,
                    selection,
                    kinds=kinds,
                    task_start_index=task_index,
                    task_total=task_total,
                )
                rows.extend(written_rows)
                task_index += len(written_rows)

    manifest = site_cf_manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Site CF calculation had {len(errors)} error(s). See {manifest}.")
    print(
        f"[site-cf] done tasks={len(rows)} total={format_duration(time.perf_counter() - stage_started)}",
        flush=True,
    )
    return manifest
