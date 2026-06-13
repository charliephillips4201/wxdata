"""One place for wxdata's folder and filename rules."""

from __future__ import annotations

import re
from pathlib import Path

from wxdata.config import WxDataConfig
from wxdata.resource_registry import resource_relative_path, sup3rcc_model_shortname
from wxdata.sources import SourceSelection

DEFAULT_SAM_FILES = {
    "wind": "configs/sam/wind_gen_standard_no_losses_2.json",
    "solar": "configs/sam/i_pvwattsv8_single_axis_backtracking_no_losses.json",
}


def safe_slug(value: str) -> str:
    """Return a filesystem-safe slug while preserving readable source names."""

    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value).strip())
    return cleaned.strip("_") or "unknown"


def climate_model_slug(climate_model: str) -> str:
    """Return a compact, readable label for a Sup3rCC model path."""

    return sup3rcc_model_shortname(climate_model)


def source_model_slug(
    source: str,
    climate_model: str | None = None,
    *,
    source_label: str | None = None,
) -> str:
    """Return a stable source label, including climate model when relevant."""

    is_sup3rcc = str(source).strip().lower().startswith("sup3rcc")
    if source_label:
        label = safe_slug(source_label)
        return f"sup3rcc_{label}" if is_sup3rcc and not label.startswith("sup3rcc_") else label
    if climate_model and is_sup3rcc:
        return f"sup3rcc_{climate_model_slug(climate_model)}"
    return safe_slug(source)


def _renewable_settings(config: WxDataConfig) -> dict[str, object]:
    settings = config.settings.get("renewables", {})
    return settings if isinstance(settings, dict) else {}


def generator_source_label(config: WxDataConfig) -> str:
    """Return the compact generator-data source label."""

    settings = _renewable_settings(config)
    raw = str(settings.get("generator_source", "eia860_2024")).strip()
    normalized = raw.replace("-", "_").lower()
    if normalized.startswith("eia_860_"):
        normalized = normalized.replace("eia_860_", "eia860_", 1)
    return safe_slug(normalized)


def generator_source_prefix(config: WxDataConfig) -> str:
    """Return the legacy-safe generator source prefix."""

    return generator_source_label(config)


def generator_status(config: WxDataConfig) -> str:
    """Return the EIA-860 status label used in regridded point filenames."""

    settings = _renewable_settings(config)
    raw = settings.get("generator_status", "operable")
    return safe_slug(str(raw)).lower() if raw not in (None, "") else ""


def generator_set_label(config: WxDataConfig) -> str:
    """Return the renewable generator-set folder label."""

    source = generator_source_label(config)
    status = generator_status(config)
    return f"{source}_{status}" if status else source


def regridded_source_slug(
    source: str,
    climate_model: str | None = None,
    *,
    source_label: str | None = None,
) -> str:
    """Return the source label for a regridded-points file."""

    base = safe_slug(source)
    if not str(source).strip().lower().startswith("sup3rcc"):
        return base
    label = source_label or (climate_model_slug(climate_model) if climate_model else "")
    return f"{base}_{safe_slug(label)}" if label else base


def regridded_points_filename(
    config: WxDataConfig,
    ba_code: str,
    source: str,
    climate_model: str | None = None,
    *,
    source_label: str | None = None,
) -> str:
    """Return the canonical EIA-860 regridded-points filename."""

    return f"{str(ba_code).upper()}_{regridded_source_slug(source, climate_model, source_label=source_label)}.csv"


def regridded_points_relative_path(
    config: WxDataConfig,
    ba_code: str,
    source: str,
    climate_model: str | None = None,
    *,
    source_label: str | None = None,
) -> Path:
    """Return the repository/local relative path for regridded renewable sites."""

    return Path(generator_set_label(config)) / regridded_points_filename(
        config,
        ba_code,
        source,
        climate_model,
        source_label=source_label,
    )


def selection_source_slug(selection: SourceSelection, source: str) -> str:
    """Return the short source label for a concrete output selection."""

    return source_model_slug(
        source,
        selection.climate_model,
        source_label=selection.source_label,
    )


def site_cf_dataset_slug(config: WxDataConfig, kind: str) -> str:
    """Return the CF/SAM configuration label used in site-CF filenames."""

    if kind not in DEFAULT_SAM_FILES:
        raise ValueError(f"Unsupported CF kind: {kind!r}")
    settings = _renewable_settings(config)
    sam_file = settings.get(f"{kind}_sam_file", DEFAULT_SAM_FILES[kind])
    return safe_slug(Path(str(sam_file)).stem or f"{kind}_cf")


def source_tree_parent(
    source: str,
    year: int,
    *,
    climate_model: str | None = None,
    source_label: str | None = None,
) -> Path:
    """Return the HSDS parent for singular sources, or mixed/{label}."""

    try:
        return resource_relative_path(source, year, climate_model=climate_model).parent
    except ValueError:
        return Path("mixed") / safe_slug(source_label or source)


def weather_h5_path(
    config: WxDataConfig,
    *,
    kind: str,
    source: str,
    year: int,
    climate_model: str | None = None,
) -> Path:
    """Return the renewable site-weather HDF5 path for one technology/source/year."""

    resource_rel = resource_relative_path(source, year, climate_model=climate_model)
    return (
        config.paths["site_weather"]
        / resource_rel.parent
        / generator_set_label(config)
        / f"{config.region_code}_{kind}_{year}.h5"
    )


def county_weather_h5_path(
    config: WxDataConfig,
    *,
    source: str,
    year: int,
    climate_model: str | None = None,
) -> Path:
    """Return the all-county load-weather HDF5 path for one source/year."""

    resource_rel = resource_relative_path(source, year, climate_model=climate_model)
    return config.paths["county_weather"] / resource_rel


def load_weather_path(config: WxDataConfig, selection: SourceSelection) -> Path:
    """Return the BA-level load-weather forcing CSV path."""

    source_name = selection_source_slug(selection, selection.load_weather_source)
    source_parent = source_tree_parent(
        selection.load_weather_source,
        selection.year,
        climate_model=selection.climate_model,
        source_label=source_name,
    )
    return (
        config.paths["ba_weather"]
        / source_parent
        / f"{config.region_code}_{source_name}_{selection.year}.csv"
    )


def site_cf_h5_path(
    config: WxDataConfig,
    selection: SourceSelection,
    *,
    kind: str,
    source: str,
) -> Path:
    """Return the site-level reV capacity-factor HDF5 path for one technology/source/year."""

    source_name = selection_source_slug(selection, source)
    dataset_name = site_cf_dataset_slug(config, kind)
    resource_rel = resource_relative_path(
        source,
        selection.year,
        climate_model=selection.climate_model,
    )
    return (
        config.paths["site_cf"]
        / resource_rel.parent
        / generator_set_label(config)
        / dataset_name
        / f"{config.region_code}_{kind}_{source_name}_{selection.year}.h5"
    )


def weighted_cf_output_path(
    config: WxDataConfig,
    selection: SourceSelection,
    *,
    kind: str,
) -> Path:
    """Return the BA-level weighted capacity-factor CSV path."""

    if kind == "wind":
        source_name = selection_source_slug(selection, selection.wind_source)
        source = selection.wind_source
    elif kind == "solar":
        source_name = selection_source_slug(selection, selection.solar_source)
        source = selection.solar_source
    else:
        raise ValueError(f"Unsupported CF kind: {kind!r}")
    source_parent = source_tree_parent(
        source,
        selection.year,
        climate_model=selection.climate_model,
        source_label=source_name,
    )
    dataset_name = site_cf_dataset_slug(config, kind)
    return (
        config.paths["ba_cf"]
        / source_parent
        / generator_set_label(config)
        / dataset_name
        / f"{config.region_code}_{kind}_{source_name}_{selection.year}.csv"
    )


def load_output_path(config: WxDataConfig, selection: SourceSelection) -> Path:
    """Return the BA-level load forecast CSV path."""

    source_name = selection_source_slug(selection, selection.load_weather_source)
    source_parent = source_tree_parent(
        selection.load_weather_source,
        selection.year,
        climate_model=selection.climate_model,
        source_label=source_name,
    )
    return (
        config.paths["ba_load"]
        / source_parent
        / f"{config.region_code}_{source_name}_{selection.year}.csv"
    )
