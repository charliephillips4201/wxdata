"""Config loading and validation for wxdata."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when a wxdata config is missing required information."""


DEFAULT_LOCAL_DATA_ROOT = Path(os.environ.get("WXDATA_LOCAL_DATA_ROOT", r"C:\wxdata_local\wxdata"))
DEFAULT_PATH_KEYS = (
    "county_weather",
    "site_weather",
    "ba_weather",
    "site_cf",
    "ba_cf",
    "ba_load",
    "actuals",
    "tell",
    "load_models",
    "manifests",
    "plots",
    "cache",
)


@dataclass(frozen=True)
class SourceWindow:
    """A source selection that applies to one or more years."""

    forecast_case: str
    years: tuple[int, ...]
    wind_source: str
    solar_source: str
    load_weather_source: str
    scenario: str = "historical"
    climate_model: str | None = None
    source_label: str | None = None
    hsds_profile: str | None = None


@dataclass(frozen=True)
class WxDataConfig:
    """Normalized top-level config."""

    region_code: str
    geography_type: str
    source_windows: tuple[SourceWindow, ...]
    target_years: tuple[int, ...]
    local_data_root: Path = DEFAULT_LOCAL_DATA_ROOT
    paths: dict[str, Path] = field(default_factory=dict)
    dry_run: bool = False
    settings: dict[str, Any] = field(default_factory=dict)


def infer_repo_root(base_dir: Path) -> Path:
    """Find the repository root from a config directory when possible."""

    for candidate in (base_dir, *base_dir.parents):
        if (candidate / "pyproject.toml").exists() or (candidate / "src" / "wxdata").exists():
            return candidate
    return base_dir


def load_config_file(path: str | Path) -> dict[str, Any]:
    """Load a YAML config, falling back to JSON-compatible YAML without PyYAML."""

    config_path = Path(path)
    text = config_path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
    except ImportError:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ConfigError(f"Config {config_path} must contain a mapping/object.")
    return data


def parse_years(raw: Any) -> tuple[int, ...]:
    """Parse either explicit years or an inclusive year range."""

    if isinstance(raw, int):
        return (raw,)
    if not isinstance(raw, list) or not raw:
        raise ConfigError("years must be an integer or non-empty list.")
    years = [int(value) for value in raw]
    return tuple(years)


def parse_year_range(raw: Any) -> tuple[int, ...]:
    """Parse an inclusive [start, end] year range."""

    if not isinstance(raw, list) or len(raw) != 2:
        raise ConfigError("year_range must be [start_year, end_year].")
    start, end = int(raw[0]), int(raw[1])
    if end < start:
        raise ConfigError("year_range end must be >= start.")
    return tuple(range(start, end + 1))


def parse_bool(raw: Any, *, default: bool = False) -> bool:
    """Parse a loose boolean from YAML/JSON config values."""

    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        value = raw.strip().lower()
        if value in {"1", "true", "yes", "y", "on"}:
            return True
        if value in {"0", "false", "no", "n", "off"}:
            return False
    raise ConfigError(f"Expected boolean value, got {raw!r}.")


def parse_source_windows(data: dict[str, Any]) -> tuple[SourceWindow, ...]:
    """Normalize source-case config into flat source windows."""

    raw_cases = data.get("forecast_cases")
    if not isinstance(raw_cases, dict) or not raw_cases:
        raise ConfigError("forecast_cases must contain at least one named case.")

    windows: list[SourceWindow] = []
    for case_name, case_windows in raw_cases.items():
        if not isinstance(case_windows, list) or not case_windows:
            raise ConfigError(f"forecast case {case_name!r} must be a non-empty list.")
        for entry in case_windows:
            if not isinstance(entry, dict):
                raise ConfigError(f"forecast case {case_name!r} entries must be mappings.")
            if "climate_label" in entry:
                raise ConfigError(
                    f"forecast case {case_name!r} uses unsupported field climate_label; "
                    "use source_label."
                )
            years = (
                parse_year_range(entry["year_range"])
                if "year_range" in entry
                else parse_years(entry.get("years"))
            )
            windows.append(
                SourceWindow(
                    forecast_case=str(case_name),
                    years=years,
                    wind_source=str(entry["wind_source"]),
                    solar_source=str(entry["solar_source"]),
                    load_weather_source=str(entry["load_weather_source"]),
                    scenario=str(entry.get("scenario", "historical")),
                    climate_model=(
                        str(entry["climate_model"]) if entry.get("climate_model") else None
                    ),
                    source_label=str(entry["source_label"]) if entry.get("source_label") else None,
                    hsds_profile=(
                        str(entry["hsds_profile"]) if entry.get("hsds_profile") else None
                    ),
                )
            )
    return tuple(windows)


def parse_county_weather_windows(data: dict[str, Any]) -> tuple[SourceWindow, ...]:
    """Normalize the national county-weather download config."""

    raw = data.get("county_weather", {})
    if not isinstance(raw, dict):
        raise ConfigError("county_weather must be a mapping/object.")
    raw_sources = raw.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ConfigError("county_weather.sources must be a non-empty list.")

    windows: list[SourceWindow] = []
    for entry in raw_sources:
        if not isinstance(entry, dict):
            raise ConfigError("county_weather.sources entries must be mappings.")
        if "source" not in entry:
            raise ConfigError("county_weather.sources entries must include source.")
        if "climate_label" in entry:
            raise ConfigError("county_weather.sources entries must use source_label, not climate_label.")
        years = (
            parse_year_range(entry["year_range"])
            if "year_range" in entry
            else parse_years(entry.get("years"))
        )
        source = str(entry["source"])
        windows.append(
            SourceWindow(
                forecast_case=str(entry.get("case", "county_weather")),
                years=years,
                wind_source=source,
                solar_source=source,
                load_weather_source=source,
                scenario=str(entry.get("scenario", "historical")),
                climate_model=(
                    str(entry["climate_model"]) if entry.get("climate_model") else None
                ),
                source_label=str(entry["source_label"]) if entry.get("source_label") else None,
                hsds_profile=(
                    str(entry["hsds_profile"]) if entry.get("hsds_profile") else None
                ),
            )
        )
    return tuple(windows)


def resolve_path(
    raw: str | None,
    base_dir: Path,
    *,
    local_data_root: Path | None = None,
    repo_root: Path | None = None,
    inputs_root: Path | None = None,
) -> Path | None:
    """Resolve a config path relative to the config file directory."""

    if raw is None:
        return None
    text = str(raw)
    if local_data_root is not None:
        text = text.replace("{local_data_root}", str(local_data_root))
    if repo_root is not None:
        text = text.replace("{repo_root}", str(repo_root))
    if inputs_root is not None:
        text = text.replace("{inputs_root}", str(inputs_root))
    path = Path(text)
    return path if path.is_absolute() else (base_dir / path).resolve()


def parse_target_years(data: dict[str, Any], windows: tuple[SourceWindow, ...]) -> tuple[int, ...]:
    """Parse explicit target years, falling back to all source-window years."""

    if "target_years" in data:
        return parse_years(data["target_years"])
    if "target_year" in data:
        return parse_years(data["target_year"])
    years = sorted({year for window in windows for year in window.years})
    return tuple(years)


def normalize_local_data_root(data: dict[str, Any], base_dir: Path) -> Path:
    """Resolve the local data root used for raw/generated files."""

    raw_root = data.get("local_data_root")
    if raw_root is None:
        paths = data.get("paths", {})
        if isinstance(paths, dict):
            raw_root = paths.get("local_data_root")
    if raw_root is None:
        return DEFAULT_LOCAL_DATA_ROOT
    return resolve_path(str(raw_root), base_dir) or DEFAULT_LOCAL_DATA_ROOT


def normalize_inputs_root(data: dict[str, Any], base_dir: Path, repo_root: Path) -> Path:
    """Resolve the local repository input folder."""

    raw_root = data.get("inputs_root")
    if raw_root is None:
        paths = data.get("paths", {})
        if isinstance(paths, dict):
            raw_root = paths.get("inputs_root")
    if raw_root is None:
        raw_root = "inputs"
    return resolve_path(str(raw_root), repo_root, repo_root=repo_root) or repo_root / "inputs"


def normalize_paths(
    data: dict[str, Any],
    base_dir: Path,
    local_data_root: Path,
    repo_root: Path,
    inputs_root: Path,
) -> dict[str, Path]:
    """Normalize named local data folders."""

    raw_paths = data.get("paths", {})
    if raw_paths is None:
        raw_paths = {}
    if not isinstance(raw_paths, dict):
        raise ConfigError("paths must be a mapping.")

    paths: dict[str, Path] = {
        "local_data_root": local_data_root,
        "repo_root": repo_root,
        "inputs_root": inputs_root,
    }
    for key in DEFAULT_PATH_KEYS:
        raw_value = raw_paths.get(key, f"{{local_data_root}}/{key}")
        path = resolve_path(
            str(raw_value),
            base_dir,
            local_data_root=local_data_root,
            repo_root=repo_root,
            inputs_root=inputs_root,
        )
        if path is None:
            raise ConfigError(f"paths.{key} could not be resolved.")
        paths[key] = path
    return paths


def resolve_config_path(config: WxDataConfig, value: object) -> Path:
    """Resolve a settings path against wxdata's standard roots."""

    text = str(value)
    for key in ("local_data_root", "repo_root", "inputs_root"):
        if key in config.paths:
            text = text.replace(f"{{{key}}}", str(config.paths[key]))
    path = Path(text).expanduser()
    if path.is_absolute():
        return path
    return (config.paths.get("repo_root", Path.cwd()) / path).resolve()


def normalize_config(data: dict[str, Any], *, base_dir: str | Path = ".") -> WxDataConfig:
    """Validate and normalize top-level config data."""

    root = Path(base_dir).resolve()
    repo_root = infer_repo_root(root)
    local_data_root = normalize_local_data_root(data, root)
    inputs_root = normalize_inputs_root(data, root, repo_root)
    source_windows = parse_source_windows(data)
    paths = normalize_paths(data, root, local_data_root, repo_root, inputs_root)
    return WxDataConfig(
        region_code=str(data["region_code"]),
        geography_type=str(data.get("geography_type", "ba")),
        source_windows=source_windows,
        target_years=parse_target_years(data, source_windows),
        local_data_root=local_data_root,
        paths=paths,
        dry_run=parse_bool(data.get("dry_run"), default=False),
        settings={
            key: value
            for key, value in data.items()
            if key
            not in {
                "region_code",
                "geography_type",
                "output",
                "inputs",
                "forecast_cases",
                "target_year",
                "target_years",
                "local_data_root",
                "inputs_root",
                "repo_root",
                "paths",
                "dry_run",
            }
        },
    )


def load_config(path: str | Path) -> WxDataConfig:
    """Load and normalize a config from disk."""

    config_path = Path(path).resolve()
    return normalize_config(load_config_file(config_path), base_dir=config_path.parent)


def load_county_weather_config(path: str | Path) -> WxDataConfig:
    """Load the national county-weather download config."""

    config_path = Path(path).resolve()
    data = load_config_file(config_path)
    windows = parse_county_weather_windows(data)
    synthesized = {
        **data,
        "region_code": str(data.get("region_code", "CONUS")),
        "geography_type": str(data.get("geography_type", "county_weather")),
        "target_years": sorted({year for window in windows for year in window.years}),
        "forecast_cases": {
            case_name: [
                {
                    "years": list(window.years),
                    "wind_source": window.wind_source,
                    "solar_source": window.solar_source,
                    "load_weather_source": window.load_weather_source,
                    "scenario": window.scenario,
                    **(
                        {"climate_model": window.climate_model}
                        if window.climate_model
                        else {}
                    ),
                    **(
                        {"source_label": window.source_label}
                        if window.source_label
                        else {}
                    ),
                    **(
                        {"hsds_profile": window.hsds_profile}
                        if window.hsds_profile
                        else {}
                    ),
                }
                for window in windows
                if window.forecast_case == case_name
            ]
            for case_name in sorted({window.forecast_case for window in windows})
        },
        "load": {"mode": "none"},
    }
    return normalize_config(synthesized, base_dir=config_path.parent)
