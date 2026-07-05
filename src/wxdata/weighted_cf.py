"""BA-level weighted wind and solar capacity-factor products.

The CSV outputs stay in capacity factor units. Analysis notebooks can multiply
these by whatever wind/solar MW mix they are testing.
"""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import h5py
import numpy as np
import pandas as pd

from wxdata.artifacts import generator_set_label, site_cf_h5_path, weighted_cf_output_path
from wxdata.config import WxDataConfig
from wxdata.miso import miso_site_map_path, miso_source_key, read_miso_site_map
from wxdata.sources import SourceSelection, selections_for_year
from wxdata.time import is_feb29


CF_KINDS = ("wind", "solar")


def _decode_time(values: np.ndarray) -> list[str]:
    return [value.decode() if isinstance(value, bytes) else str(value) for value in values]


def _decode_strings(values: np.ndarray) -> np.ndarray:
    return np.asarray([value.decode() if isinstance(value, bytes) else str(value) for value in values])


def _weights(h5_file: h5py.File) -> np.ndarray:
    """Return site weights; EIA-860 nameplate is used only for CF weighting."""

    if "nameplate_mw" in h5_file:
        weights = np.asarray(h5_file["nameplate_mw"][:], dtype=float)
    elif "gids" in h5_file:
        weights = np.ones(int(h5_file["gids"].shape[0]))
    else:
        weights = np.ones(1)
    if not np.isfinite(weights).any() or np.nansum(weights) <= 0:
        return np.ones_like(weights, dtype=float)
    return weights


def _weighted_average(matrix: np.ndarray, weights: np.ndarray) -> np.ndarray:
    values = np.asarray(matrix, dtype=float)
    if values.ndim == 1:
        return values
    if values.shape[1] == 0 or len(weights) == 0:
        return np.zeros(values.shape[0], dtype=float)
    if len(weights) != values.shape[1]:
        return np.nanmean(values, axis=1)
    return np.average(values, axis=1, weights=weights)


def _subset_for_ba(h5_file: h5py.File, ba_code: str) -> np.ndarray:
    if "ba_code" not in h5_file:
        raise KeyError(
            f"Cannot build {ba_code} weighted CF because the site CF H5 does not contain ba_code metadata."
        )
    codes = _decode_strings(h5_file["ba_code"][:])
    return codes == ba_code.upper()


@lru_cache(maxsize=None)
def _cached_miso_site_map(path: str) -> pd.DataFrame:
    return read_miso_site_map(Path(path))


def _subset_for_miso_subregion(
    h5_file: h5py.File,
    config: WxDataConfig,
    selection: SourceSelection,
    *,
    kind: str,
    ba_code: str,
) -> np.ndarray:
    if "gids" not in h5_file:
        raise KeyError(
            f"Cannot build {ba_code} weighted CF because the total MISO site CF H5 "
            "does not contain gids for the reviewed subregion workbook join."
        )

    source = _source_for_kind(selection, kind)
    source_key = miso_source_key(source, selection, kind=kind)
    map_path = miso_site_map_path(config)
    site_map = _cached_miso_site_map(str(map_path))
    subset = site_map[
        (site_map["generator_set"] == generator_set_label(config))
        & (site_map["source_key"] == source_key)
    ].copy()
    if subset.empty:
        raise ValueError(f"No MISO renewable subregion rows for {generator_set_label(config)} {source_key}.")

    subset = subset.drop_duplicates(subset=["gid"], keep="last")
    gids = pd.Series(np.asarray(h5_file["gids"][:], dtype="int64"), name="gid")
    joined = pd.DataFrame({"gid": gids}).merge(
        subset[["gid", "ba_code"]],
        on="gid",
        how="left",
        sort=False,
    )
    missing = joined["ba_code"].fillna("").astype(str).str.strip().eq("")
    if missing.any():
        sample = ", ".join(str(value) for value in gids.loc[missing].head(5).tolist())
        raise ValueError(f"{map_path} is missing MISO renewable subregion rows for {source_key} gids: {sample}")
    return joined["ba_code"].astype(str).str.strip().str.upper().eq(ba_code.upper()).to_numpy(dtype=bool)


def _cf_dataset_from_h5(h5_file: h5py.File, kind: str) -> str:
    preferred = f"{kind}_cf"
    if preferred in h5_file:
        return preferred
    for key in h5_file.keys():
        if key in {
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
        }:
            continue
        if h5_file[key].ndim == 2:
            return key
    raise KeyError(f"No site-level {kind} CF dataset found.")


def weighted_cf_frame(
    cf_path: Path,
    *,
    kind: str,
    ba_code: str | None = None,
    config: WxDataConfig | None = None,
    selection: SourceSelection | None = None,
) -> pd.DataFrame:
    """Return hourly BA-level weighted CF for one technology."""

    if not cf_path.exists():
        raise FileNotFoundError(f"Missing site CF H5: {cf_path}")
    with h5py.File(cf_path, "r") as h5_file:
        dataset_name = _cf_dataset_from_h5(h5_file, kind)
        times = _decode_time(h5_file["time_utc"][:])
        weights = _weights(h5_file)
        cf_matrix = np.asarray(h5_file[dataset_name][:], dtype=float)
        if ba_code:
            if ba_code.upper().startswith("MISO_") and config is not None and selection is not None:
                keep = _subset_for_miso_subregion(h5_file, config, selection, kind=kind, ba_code=ba_code)
            else:
                keep = _subset_for_ba(h5_file, ba_code)
            weights = weights[keep]
            cf_matrix = cf_matrix[:, keep]
    weighted_cf = _weighted_average(cf_matrix, weights)
    if len(weighted_cf) < len(times):
        times = _align_times_to_cf(times, len(weighted_cf))
    elif len(weighted_cf) > len(times):
        weighted_cf = weighted_cf[: len(times)]
    return _cf_frame(times, weighted_cf, f"{kind}_cf")


def _align_times_to_cf(times: list[str], cf_length: int) -> list[str]:
    """Return CF timestamps, preserving drop-leap convention when possible."""

    no_leap = [time for time in times if not is_feb29(time)]
    if len(no_leap) == cf_length:
        return no_leap
    return times[:cf_length]


def _cf_frame(times: list[str], cf: np.ndarray, column: str) -> pd.DataFrame:
    """Return hourly CF rows, matching legacy top-of-hour filtering."""

    frame = pd.DataFrame(
        {
            "time_utc": pd.to_datetime(times, utc=True, errors="coerce"),
            column: np.asarray(cf, dtype=float),
        }
    ).dropna(subset=["time_utc"])
    frame = frame.sort_values("time_utc")
    frame = frame.loc[frame["time_utc"].dt.minute == 0].copy()
    frame["time_utc"] = frame["time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return frame.drop_duplicates(subset=["time_utc"], keep="last")


def _source_for_kind(selection: SourceSelection, kind: str) -> str:
    if kind == "wind":
        return selection.wind_source
    if kind == "solar":
        return selection.solar_source
    raise ValueError(f"Unsupported CF kind: {kind!r}")


def _miso_parent_config(config: WxDataConfig) -> WxDataConfig:
    if config.region_code.upper().startswith("MISO_"):
        return replace(config, region_code="MISO")
    return config


def _subregion_ba_code(config: WxDataConfig) -> str | None:
    code = config.region_code.upper()
    return code if code.startswith("MISO_") else None


def write_weighted_cf_csv(config: WxDataConfig, selection: SourceSelection, *, kind: str) -> Path:
    """Write one BA-level weighted CF CSV for wind or solar."""

    source = _source_for_kind(selection, kind)
    parent_config = _miso_parent_config(config)
    cf_h5 = site_cf_h5_path(parent_config, selection, kind=kind, source=source)
    frame = weighted_cf_frame(
        cf_h5,
        kind=kind,
        ba_code=_subregion_ba_code(config),
        config=parent_config,
        selection=selection,
    )
    out_path = weighted_cf_output_path(config, selection, kind=kind)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frame.loc[:, ["time_utc", f"{kind}_cf"]].to_csv(out_path, index=False)
    return out_path


def weighted_cf_manifest_path(config: WxDataConfig) -> Path:
    return config.paths["manifests"] / f"{config.region_code}_weighted_cf_manifest.csv"


def planned_weighted_cf(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    """Return the BA-level weighted CF CSVs that a compute command would touch."""

    rows: list[dict[str, object]] = []
    for target_config in _weighted_cf_configs(config):
        for year in config.target_years:
            if years is not None and year not in years:
                continue
            for selection in selections_for_year(config.source_windows, year):
                for kind in CF_KINDS:
                    if kinds is not None and kind not in kinds:
                        continue
                    source = _source_for_kind(selection, kind)
                    cf_h5 = site_cf_h5_path(
                        _miso_parent_config(target_config),
                        selection,
                        kind=kind,
                        source=source,
                    )
                    out_path = weighted_cf_output_path(target_config, selection, kind=kind)
                    if not cf_h5.exists():
                        action = "missing input"
                    else:
                        action = "overwrite" if out_path.exists() else "create"
                    rows.append(
                        {
                            "label": f"{target_config.region_code} weighted {kind} CF {selection.year}",
                            "region_code": target_config.region_code,
                            "year": selection.year,
                            "forecast_case": selection.forecast_case,
                            "technology": kind,
                            "weather_source": source,
                            "input_h5": str(cf_h5),
                            "output_csv": str(out_path),
                            "file_format": "csv",
                            "expected_columns": ("time_utc", f"{kind}_cf"),
                            "action": action,
                        }
                    )
    return rows


def compute_weighted_cf_for_kind(
    config: WxDataConfig,
    selection: SourceSelection,
    *,
    kind: str,
) -> dict[str, object]:
    source = _source_for_kind(selection, kind)
    cf_h5 = site_cf_h5_path(_miso_parent_config(config), selection, kind=kind, source=source)
    out_path = weighted_cf_output_path(config, selection, kind=kind)
    row: dict[str, object] = {
        "region_code": config.region_code,
        "year": selection.year,
        "forecast_case": selection.forecast_case,
        "technology": kind,
        "weather_source": selection.weather_source,
        "input_h5": str(cf_h5),
        "output_csv": str(out_path),
        "status": "pending",
        "error": "",
    }
    try:
        written = write_weighted_cf_csv(config, selection, kind=kind)
        row["status"] = "ok"
        row["output_csv"] = str(written)
        row["rows_written"] = len(pd.read_csv(written))
    except Exception as exc:
        row["status"] = "error"
        row["error"] = str(exc)
    return row


def compute_weighted_cf_for_selection(
    config: WxDataConfig,
    selection: SourceSelection,
    *,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    selected = [kind for kind in CF_KINDS if kinds is None or kind in kinds]
    return [compute_weighted_cf_for_kind(config, selection, kind=kind) for kind in selected]


def _weighted_cf_configs(config: WxDataConfig) -> list[WxDataConfig]:
    from wxdata.load import miso_renewable_subregion_configs

    subregions = miso_renewable_subregion_configs(config)
    return [config, *subregions] if subregions else [config]


def compute_weighted_cf(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> Path:
    """Weight site-level CF by nameplate and write BA-level wind/solar CSVs."""

    rows: list[dict[str, object]] = []
    for target_config in _weighted_cf_configs(config):
        for year in config.target_years:
            if years is not None and year not in years:
                continue
            for selection in selections_for_year(config.source_windows, year):
                rows.extend(compute_weighted_cf_for_selection(target_config, selection, kinds=kinds))

    manifest = weighted_cf_manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Weighted CF calculation had {len(errors)} error(s). See {manifest}.")
    return manifest
