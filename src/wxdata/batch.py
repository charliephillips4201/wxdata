"""Batch config expansion for multi-BA forecast runs."""

from __future__ import annotations

import copy
import csv
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from wxdata.config import (
    ConfigError,
    WxDataConfig,
    infer_repo_root,
    load_config,
    load_config_file,
    normalize_config,
    normalize_inputs_root,
)
from wxdata.ba_weather import (
    aggregate_load_weather,
    load_weather_manifest_path,
    planned_load_weather_aggregation,
)
from wxdata.eia import (
    download_eia_actuals,
    manifest_path as eia_actuals_manifest_path,
    planned_eia_actuals,
)
from wxdata.load import (
    clean_load_actuals,
    cleaned_load_actuals_manifest_path,
    forecast_load,
    manifest_path as load_manifest_path,
    planned_clean_load_actuals,
    planned_load_forecasts,
)
from wxdata.load_settings import local_timezone_for_region
from wxdata.rev_cf import (
    compute_site_cf,
    planned_site_cf,
    site_cf_manifest_path,
)
from wxdata.site_weather import (
    download_site_weather,
    planned_site_weather_downloads,
    site_weather_manifest_path,
)
from wxdata.weighted_cf import (
    compute_weighted_cf,
    planned_weighted_cf,
    weighted_cf_manifest_path,
)


@dataclass(frozen=True)
class RegionSpec:
    region_code: str
    tell_region: str | None = None


@dataclass(frozen=True)
class ConfigSet:
    """One loaded config, or a batch-expanded set of per-region configs."""

    label: str
    configs: tuple[WxDataConfig, ...]
    is_batch: bool = False

    @property
    def first(self) -> WxDataConfig:
        if not self.configs:
            raise ConfigError("Config batch did not expand to any regions.")
        return self.configs[0]


def load_config_set(path: str | Path) -> ConfigSet:
    """Load a config path as either one config or a batch of region configs."""

    config_path = Path(path).resolve()
    data = load_config_file(config_path)
    batch = _batch_settings(data)
    raw_region_codes = data.get("region_codes", batch.get("region_codes"))
    if raw_region_codes is None:
        config = load_config(config_path)
        return ConfigSet(label=config.region_code, configs=(config,), is_batch=False)

    base_dir = config_path.parent
    specs = _region_specs(raw_region_codes, data, batch, base_dir)
    contains_miso_subregions = any(spec.region_code.startswith("MISO_") for spec in specs)
    child_configs = tuple(
        normalize_config(
            _child_config_data(
                data,
                spec,
                base_dir=base_dir,
                contains_miso_subregions=contains_miso_subregions,
            ),
            base_dir=base_dir,
        )
        for spec in specs
    )
    if not child_configs:
        raise ConfigError(f"Config {config_path} did not expand to any regions.")
    label = str(batch.get("label") or data.get("batch_label") or "ALL_BAS")
    return ConfigSet(label=label, configs=child_configs, is_batch=True)


def planned_load_forecasts_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the combined load forecast plan for one or more region configs."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(planned_load_forecasts(config, years=years))
    return rows


def planned_eia_actuals_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the combined EIA actuals plan for one or more region configs."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(planned_eia_actuals(config, years=years))
    return rows


def planned_clean_load_actuals_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the combined cleaned EIA load actuals plan."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(planned_clean_load_actuals(config, years=years))
    return rows


def planned_site_weather_downloads_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
    hsds_profile: str | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    """Return the combined renewable site-weather download plan."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(
            planned_site_weather_downloads(
                config,
                years=years,
                hsds_profile=hsds_profile,
                kinds=kinds,
            )
        )
    return rows


def planned_site_cf_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    """Return the combined renewable site-CF plan."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(planned_site_cf(config, years=years, kinds=kinds))
    return rows


def planned_weighted_cf_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, object]]:
    """Return the combined BA-level weighted renewable CF plan."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(planned_weighted_cf(config, years=years, kinds=kinds))
    return rows


def planned_load_weather_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the combined BA-weather aggregation plan."""

    rows: list[dict[str, object]] = []
    for config in config_set.configs:
        rows.extend(planned_load_weather_aggregation(config, years=years))
    return rows


def load_forecast_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the load forecast manifest path for a config set."""

    if not config_set.is_batch:
        return load_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_load_forecast_manifest.csv"


def eia_actuals_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the EIA actuals manifest path for a config set."""

    if not config_set.is_batch:
        return eia_actuals_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_eia930_actuals_manifest.csv"


def cleaned_load_actuals_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the cleaned EIA load actuals manifest path for a config set."""

    if not config_set.is_batch:
        return cleaned_load_actuals_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_cleaned_load_actuals_manifest.csv"


def site_weather_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the renewable site-weather manifest path for a config set."""

    if not config_set.is_batch:
        return site_weather_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_site_weather_manifest.csv"


def site_cf_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the renewable site-CF manifest path for a config set."""

    if not config_set.is_batch:
        return site_cf_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_site_cf_manifest.csv"


def weighted_cf_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the weighted renewable CF manifest path for a config set."""

    if not config_set.is_batch:
        return weighted_cf_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_weighted_cf_manifest.csv"


def load_weather_manifest_path_for_set(config_set: ConfigSet) -> Path:
    """Return the BA-weather aggregation manifest path for a config set."""

    if not config_set.is_batch:
        return load_weather_manifest_path(config_set.first)
    return config_set.first.paths["manifests"] / f"{config_set.label}_load_weather_manifest.csv"


def aggregate_load_weather_for_set(config_set: ConfigSet, *, years: set[int] | None = None) -> Path:
    """Run BA-weather aggregation for one or more region configs."""

    if not config_set.is_batch:
        return aggregate_load_weather(config_set.first, years=years)

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        started_at = time.time()
        try:
            child_manifest = aggregate_load_weather(config, years=years)
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = load_weather_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(
                    {
                        "batch_region_code": config.region_code,
                        "region_code": config.region_code,
                        "status": "error",
                        "error": str(exc),
                    }
                )
                continue

        frame = pd.read_csv(child_manifest)
        frame.insert(0, "batch_region_code", config.region_code)
        rows.extend(frame.to_dict("records"))

    manifest = load_weather_manifest_path_for_set(config_set)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"BA-weather batch had {error_count} error(s). See {manifest}.")
    return manifest


def forecast_load_for_set(config_set: ConfigSet, *, years: set[int] | None = None) -> Path:
    """Run load forecasts for one or more region configs."""

    if not config_set.is_batch:
        return forecast_load(config_set.first, years=years)

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        started_at = time.time()
        try:
            child_manifest = forecast_load(config, years=years)
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = load_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(
                    {
                        "batch_region_code": config.region_code,
                        "region_code": config.region_code,
                        "status": "error",
                        "error": str(exc),
                    }
                )
                continue

        frame = pd.read_csv(child_manifest)
        frame.insert(0, "batch_region_code", config.region_code)
        rows.extend(frame.to_dict("records"))

    manifest = load_forecast_manifest_path_for_set(config_set)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"Load forecast batch had {error_count} error(s). See {manifest}.")
    return manifest


def download_eia_actuals_for_set(
    config_set: ConfigSet,
    *,
    api_key: str | None = None,
    years: set[int] | None = None,
) -> Path:
    """Download EIA actuals for one or more region configs."""

    if not config_set.is_batch:
        return download_eia_actuals(config_set.first, api_key=api_key, years=years)

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        if not planned_eia_actuals(config, years=years):
            continue
        started_at = time.time()
        try:
            child_manifest = download_eia_actuals(config, api_key=api_key, years=years)
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = eia_actuals_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(
                    {
                        "batch_region_code": config.region_code,
                        "region_code": config.region_code,
                        "status": "error",
                        "error": str(exc),
                    }
                )
                continue

        frame = pd.read_csv(child_manifest)
        frame.insert(0, "batch_region_code", config.region_code)
        rows.extend(frame.to_dict("records"))

    manifest = eia_actuals_manifest_path_for_set(config_set)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"EIA actuals batch had {error_count} error(s). See {manifest}.")
    return manifest


def clean_load_actuals_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
) -> Path:
    """Clean raw EIA-930 load actuals for one or more region configs."""

    if not config_set.is_batch:
        return clean_load_actuals(config_set.first, years=years)

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        if not planned_clean_load_actuals(config, years=years):
            continue
        started_at = time.time()
        try:
            child_manifest = clean_load_actuals(config, years=years)
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = cleaned_load_actuals_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(
                    {
                        "batch_region_code": config.region_code,
                        "region_code": config.region_code,
                        "status": "error",
                        "error": str(exc),
                    }
                )
                continue

        frame = pd.read_csv(child_manifest)
        frame.insert(0, "batch_region_code", config.region_code)
        rows.extend(frame.to_dict("records"))

    manifest = cleaned_load_actuals_manifest_path_for_set(config_set)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"Cleaned load actuals batch had {error_count} error(s). See {manifest}.")
    return manifest


def download_site_weather_for_set(
    config_set: ConfigSet,
    *,
    api_key: str | None = None,
    years: set[int] | None = None,
    hsds_profile: str | None = None,
    kinds: set[str] | None = None,
) -> Path:
    """Download renewable site weather for one or more region configs."""

    if not config_set.is_batch:
        return download_site_weather(
            config_set.first,
            api_key=api_key,
            years=years,
            hsds_profile=hsds_profile,
            kinds=kinds,
        )

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        if not planned_site_weather_downloads(
            config,
            years=years,
            hsds_profile=hsds_profile,
            kinds=kinds,
        ):
            continue
        started_at = time.time()
        try:
            child_manifest = download_site_weather(
                config,
                api_key=api_key,
                years=years,
                hsds_profile=hsds_profile,
                kinds=kinds,
            )
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = site_weather_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(_batch_error_row(config.region_code, exc))
                continue

        _extend_manifest_rows(rows, child_manifest, config.region_code)

    manifest = site_weather_manifest_path_for_set(config_set)
    _write_combined_manifest(manifest, rows)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"Site weather batch had {error_count} error(s). See {manifest}.")
    return manifest


def compute_site_cf_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> Path:
    """Compute renewable site CF for one or more region configs."""

    if not config_set.is_batch:
        return compute_site_cf(config_set.first, years=years, kinds=kinds)

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        if not planned_site_cf(config, years=years, kinds=kinds):
            continue
        started_at = time.time()
        try:
            child_manifest = compute_site_cf(config, years=years, kinds=kinds)
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = site_cf_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(_batch_error_row(config.region_code, exc))
                continue

        _extend_manifest_rows(rows, child_manifest, config.region_code)

    manifest = site_cf_manifest_path_for_set(config_set)
    _write_combined_manifest(manifest, rows)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"Site CF batch had {error_count} error(s). See {manifest}.")
    return manifest


def compute_weighted_cf_for_set(
    config_set: ConfigSet,
    *,
    years: set[int] | None = None,
    kinds: set[str] | None = None,
) -> Path:
    """Compute BA-level weighted renewable CF for one or more region configs."""

    if not config_set.is_batch:
        return compute_weighted_cf(config_set.first, years=years, kinds=kinds)

    rows: list[dict[str, object]] = []
    child_errors: list[str] = []
    for config in config_set.configs:
        if not planned_weighted_cf(config, years=years, kinds=kinds):
            continue
        started_at = time.time()
        try:
            child_manifest = compute_weighted_cf(config, years=years, kinds=kinds)
        except Exception as exc:
            child_errors.append(f"{config.region_code}: {exc}")
            child_manifest = weighted_cf_manifest_path(config)
            if not _manifest_was_updated(child_manifest, started_at):
                rows.append(_batch_error_row(config.region_code, exc))
                continue

        _extend_manifest_rows(rows, child_manifest, config.region_code)

    manifest = weighted_cf_manifest_path_for_set(config_set)
    _write_combined_manifest(manifest, rows)
    error_rows = [row for row in rows if str(row.get("status", "")).lower() == "error"]
    if child_errors or error_rows:
        error_count = len(error_rows) or len(child_errors)
        raise RuntimeError(f"Weighted CF batch had {error_count} error(s). See {manifest}.")
    return manifest


def _manifest_was_updated(path: Path, started_at: float) -> bool:
    return path.exists() and path.stat().st_mtime >= started_at


def _batch_error_row(region_code: str, exc: Exception) -> dict[str, object]:
    return {
        "batch_region_code": region_code,
        "region_code": region_code,
        "status": "error",
        "error": str(exc),
    }


def _extend_manifest_rows(
    rows: list[dict[str, object]],
    child_manifest: Path,
    region_code: str,
) -> None:
    frame = pd.read_csv(child_manifest)
    frame.insert(0, "batch_region_code", region_code)
    rows.extend(frame.to_dict("records"))


def _write_combined_manifest(manifest: Path, rows: list[dict[str, object]]) -> None:
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(manifest, index=False)


def _batch_settings(data: dict[str, Any]) -> dict[str, Any]:
    raw = data.get("batch", {})
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError("batch must be a mapping/object.")
    return raw


def _region_specs(
    raw: object,
    data: dict[str, Any],
    batch: dict[str, Any],
    base_dir: Path,
) -> tuple[RegionSpec, ...]:
    if isinstance(raw, str) and raw.strip().lower() in {"all", "all_bas", "county_mapping"}:
        specs = _county_mapping_region_specs(data, batch, base_dir)
    elif isinstance(raw, dict):
        region_settings = {**raw, **batch}
        source = str(raw.get("source", "")).strip().lower()
        if source in {"all", "all_bas", "county_mapping"}:
            specs = _county_mapping_region_specs(data, region_settings, base_dir)
        elif source in {"regridded_points", "eia860_regridded"}:
            specs = _regridded_points_region_specs(data, region_settings, base_dir)
        elif "codes" in raw:
            specs = _explicit_region_specs(raw["codes"])
        else:
            raise ConfigError(
                "region_codes mapping must include source: county_mapping, "
                "source: regridded_points, or codes."
            )
        return _filter_region_specs(specs, region_settings)
    else:
        specs = _explicit_region_specs(raw)
    return _filter_region_specs(specs, batch)


def _explicit_region_specs(raw: object) -> tuple[RegionSpec, ...]:
    if isinstance(raw, str):
        return (RegionSpec(region_code=raw.strip().upper(), tell_region=_default_tell_region(raw)),)
    if not isinstance(raw, list) or not raw:
        raise ConfigError("region_codes must be county_mapping, a region string, or a non-empty list.")
    specs: list[RegionSpec] = []
    for entry in raw:
        if isinstance(entry, str):
            specs.append(
                RegionSpec(
                    region_code=entry.strip().upper(),
                    tell_region=_default_tell_region(entry),
                )
            )
        elif isinstance(entry, dict):
            code = str(entry.get("region_code") or entry.get("ba_code") or "").strip().upper()
            if not code:
                raise ConfigError("region_codes entries must include region_code.")
            specs.append(
                RegionSpec(
                    region_code=code,
                    tell_region=str(entry.get("tell_region") or _default_tell_region(code)),
                )
            )
        else:
            raise ConfigError("region_codes entries must be strings or mappings.")
    return tuple(specs)


def _county_mapping_region_specs(
    data: dict[str, Any],
    batch: dict[str, Any],
    base_dir: Path,
) -> tuple[RegionSpec, ...]:
    repo_root = infer_repo_root(base_dir)
    inputs_root = normalize_inputs_root(data, base_dir, repo_root)
    mapping_path = Path(
        batch.get(
            "county_mapping",
            inputs_root / "county_mapping" / "ba_service_territory_2019.csv",
        )
    )
    if not mapping_path.is_absolute():
        mapping_path = (repo_root / mapping_path).resolve()
    if not mapping_path.exists():
        raise ConfigError(f"Missing county mapping for batch region expansion: {mapping_path}")

    specs: dict[str, RegionSpec] = {}
    with mapping_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        for row in reader:
            code = str(row.get("BA_Code") or row.get("ba_code") or "").strip().upper()
            if not code or code in specs:
                continue
            specs[code] = RegionSpec(
                region_code=code,
                tell_region=_tell_region_from_ba_number(code, row.get("BA_Number")),
            )
    return tuple(specs[code] for code in sorted(specs))


def _regridded_points_region_specs(
    data: dict[str, Any],
    batch: dict[str, Any],
    base_dir: Path,
) -> tuple[RegionSpec, ...]:
    repo_root = infer_repo_root(base_dir)
    inputs_root = normalize_inputs_root(data, base_dir, repo_root)
    generator_set = str(batch.get("generator_set") or "").strip()
    if not generator_set:
        raise ConfigError("region_codes source: regridded_points requires generator_set.")

    root = Path(generator_set)
    if not root.is_absolute():
        root = inputs_root / "regridded_points" / root
    if not root.exists():
        raise ConfigError(f"Missing regridded-points folder for batch region expansion: {root}")

    patterns = _string_list(batch.get("patterns", batch.get("pattern", "*.csv")))
    specs: dict[str, RegionSpec] = {}
    for pattern in patterns:
        for path in root.glob(pattern):
            if not path.is_file():
                continue
            code = _ba_code_from_regridded_filename(path.name)
            specs.setdefault(code, RegionSpec(region_code=code, tell_region=_default_tell_region(code)))
    if not specs:
        raise ConfigError(
            "No regridded-point CSVs matched batch region_codes pattern(s): "
            + ", ".join(patterns)
        )
    return tuple(specs[code] for code in sorted(specs))


def _ba_code_from_regridded_filename(name: str) -> str:
    stem = Path(name).stem
    for marker in ("_sup3rcc_", "_bchrrr", "_nsrdb", "_wtk"):
        if marker in stem:
            return stem.split(marker, 1)[0].upper()
    return stem.split("_", 1)[0].upper()


def _filter_region_specs(
    specs: tuple[RegionSpec, ...],
    batch: dict[str, Any],
) -> tuple[RegionSpec, ...]:
    include_miso_total = _as_bool(batch.get("include_miso_total"), default=True)
    include_miso_subregions = _as_bool(batch.get("include_miso_subregions"), default=True)
    include = _code_set(batch.get("include"))
    exclude = _code_set(batch.get("exclude"))

    out: list[RegionSpec] = []
    for spec in specs:
        code = spec.region_code
        if code == "MISO" and not include_miso_total:
            continue
        if code.startswith("MISO_") and not include_miso_subregions:
            continue
        if include is not None and code not in include:
            continue
        if exclude is not None and code in exclude:
            continue
        out.append(spec)
    return tuple(out)


def _code_set(raw: object) -> set[str] | None:
    if raw in (None, ""):
        return None
    if isinstance(raw, str):
        return {part.strip().upper() for part in raw.split(",") if part.strip()}
    if isinstance(raw, list):
        return {str(part).strip().upper() for part in raw if str(part).strip()}
    raise ConfigError("batch include/exclude filters must be a string or list.")


def _string_list(raw: object) -> list[str]:
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    if isinstance(raw, list):
        values = [str(part).strip() for part in raw if str(part).strip()]
        if values:
            return values
    raise ConfigError("batch patterns must be a string or non-empty list.")


def _child_config_data(
    data: dict[str, Any],
    spec: RegionSpec,
    *,
    base_dir: Path,
    contains_miso_subregions: bool,
) -> dict[str, Any]:
    child = copy.deepcopy(data)
    child.pop("region_codes", None)
    child.pop("batch", None)
    child.pop("batch_label", None)
    child["region_code"] = spec.region_code

    raw_load = child.get("load", {})
    if raw_load is None:
        raw_load = {}
    if not isinstance(raw_load, dict):
        raise ConfigError("load must be a mapping/object for batch configs.")
    load = copy.deepcopy(raw_load)
    load["ba_code"] = spec.region_code
    load["ba_weather_code"] = spec.region_code
    load["tell_region"] = spec.tell_region or _default_tell_region(spec.region_code)
    if str(load.get("mode", "")).strip().lower() != "none":
        load["local_timezone"] = local_timezone_for_region(spec.region_code)
    prefer_compiled = _as_bool(load.get("prefer_compiled_load_actuals"), default=False)
    if prefer_compiled and _compiled_load_actual_path(data, base_dir, spec.region_code).exists():
        load["actuals_source"] = "compiled_inputs"
        load["include_tell_training_inputs"] = False
    keep_miso_children = (
        spec.region_code == "MISO"
        and not contains_miso_subregions
        and _as_bool(load.get("miso_subregions"), default=False)
    )
    load["miso_subregions"] = keep_miso_children
    child["load"] = load

    raw_renewables = child.get("renewables")
    if isinstance(raw_renewables, dict):
        renewables = copy.deepcopy(raw_renewables)
        if spec.region_code != "MISO" or contains_miso_subregions:
            renewables["miso_subregions"] = False
        child["renewables"] = renewables
    return child


def _compiled_load_actual_path(data: dict[str, Any], base_dir: Path, region_code: str) -> Path:
    repo_root = infer_repo_root(base_dir)
    inputs_root = normalize_inputs_root(data, base_dir, repo_root)
    return inputs_root / "load_actuals" / f"{region_code}_hourly_load.csv"


def _tell_region_from_ba_number(region_code: str, raw: object) -> str:
    if region_code.startswith("MISO_"):
        return region_code.split("_", 1)[1]
    text = str(raw or "").strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text or _default_tell_region(region_code)


def _default_tell_region(region_code: object) -> str:
    code = str(region_code).strip().upper()
    if code.startswith("MISO_"):
        return code.split("_", 1)[1]
    return code


def _as_bool(value: object, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    raise ConfigError(f"Expected boolean value, got {value!r}.")
