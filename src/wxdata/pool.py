"""Build pooled-region scenario metrics from BA scenario-metric outputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from wxdata.artifacts import safe_slug
from wxdata.config import ConfigError, load_config_file, parse_bool, resolve_path
from wxdata.net_load import (
    SCENARIO_MANIFEST_COLUMNS,
    SCENARIO_METRIC_COLUMNS,
    installed_scenario_name,
    load_net_load_config,
    renewable_model_case,
)


POOL_BUILD_MANIFEST_COLUMNS = (
    "pooled_region",
    "source_bundle",
    "start_year",
    "end_year",
    "status",
    "skip_or_failure_reason",
    "member_bas",
    "scenarios_written",
    "rows_written",
    "input_dir",
    "output_path",
    "build_manifest_path",
    "scenario_manifest_path",
    "elapsed_seconds",
)


@dataclass(frozen=True)
class PoolRegion:
    """One pooled region and the BA scenario-metric files that define it."""

    region_code: str
    members: tuple[str, ...]


@dataclass(frozen=True)
class PoolConfig:
    """Normalized pooled-region scenario-metric config."""

    config_path: Path
    local_data_root: Path
    source_bundle: str
    start_year: int
    end_year: int
    generator_set: str
    renewable_model_case: str
    scenario_metrics_root: Path
    output_root: Path
    pools: tuple[PoolRegion, ...]
    wind_loss_pct: float
    solar_loss_pct: float
    include_eia860_operable: bool
    split_wind_shares: tuple[float, ...]
    dry_run: bool

    @property
    def period_label(self) -> str:
        return f"{self.start_year}_{self.end_year}"

    @property
    def analysis_period(self) -> str:
        return f"{self.source_bundle}_{self.period_label}"


def load_pool_config(path: str | Path) -> PoolConfig:
    """Load and normalize a pooled-region build config."""

    config_path = Path(path).resolve()
    raw = load_config_file(config_path)
    base_dir = config_path.parent
    net_config = None
    if raw.get("net_load_config"):
        net_path = resolve_path(str(raw["net_load_config"]), base_dir)
        if net_path is None:
            raise ConfigError(f"Could not resolve net_load_config: {raw['net_load_config']}")
        net_config = load_net_load_config(net_path)

    local_data_root = Path(
        raw.get("local_data_root")
        or (net_config.local_data_root if net_config is not None else "C:/wxdata_local/wxdata")
    )
    source_bundle = safe_slug(raw.get("source_bundle") or (net_config.source_bundle if net_config else "unknown"))
    start_year = int(raw.get("start_year") or (net_config.start_year if net_config else 0))
    end_year = int(raw.get("end_year") or (net_config.end_year if net_config else 0))
    if start_year <= 0 or end_year < start_year:
        raise ConfigError("pool config must define a valid start_year/end_year.")
    generator_set = str(raw.get("generator_set") or (net_config.generator_set if net_config else ""))
    model_case = str(raw.get("renewable_model_case") or (renewable_model_case(net_config) if net_config else ""))
    if not generator_set or not model_case:
        raise ConfigError("pool config requires generator_set and renewable_model_case, or net_load_config.")

    scenario_metrics_root = _resolve_pool_path(
        raw.get("scenario_metrics_root"),
        base_dir,
        default=(
            net_config.output_root / "mixed" / source_bundle / generator_set / model_case
            if net_config is not None
            else local_data_root / "scenario_metrics" / "mixed" / source_bundle / generator_set / model_case
        ),
    )
    output_root = _resolve_pool_path(
        raw.get("output_root"),
        base_dir,
        default=local_data_root / "pooled_scenario_metrics",
    )
    scenarios = raw.get("scenarios", {})
    if scenarios is None:
        scenarios = {}
    if not isinstance(scenarios, dict):
        raise ConfigError("pool scenarios must be a mapping when provided.")
    split_wind_shares = tuple(
        float(value)
        for value in scenarios.get(
            "split_wind_shares",
            net_config.split_wind_shares if net_config is not None else (0.0, 0.25, 0.5, 0.75, 1.0),
        )
    )
    include_eia860_operable = parse_bool(
        scenarios.get("include_eia860_operable"),
        default=net_config.include_eia860_operable if net_config is not None else True,
    )
    pools = tuple(_parse_pool_region(entry) for entry in _required_list(raw, "pools"))
    return PoolConfig(
        config_path=config_path,
        local_data_root=local_data_root,
        source_bundle=source_bundle,
        start_year=start_year,
        end_year=end_year,
        generator_set=generator_set,
        renewable_model_case=model_case,
        scenario_metrics_root=scenario_metrics_root,
        output_root=output_root,
        pools=pools,
        wind_loss_pct=float(raw.get("wind_loss_pct") or (net_config.wind_loss_pct if net_config else 0.0)),
        solar_loss_pct=float(raw.get("solar_loss_pct") or (net_config.solar_loss_pct if net_config else 0.0)),
        include_eia860_operable=include_eia860_operable,
        split_wind_shares=split_wind_shares,
        dry_run=parse_bool(raw.get("dry_run"), default=False),
    )


def planned_pool_builds(config: PoolConfig) -> list[dict[str, object]]:
    """Return a dry-run plan for configured pooled-region builds."""

    rows: list[dict[str, object]] = []
    paths = _case_paths(config)
    for pool in config.pools:
        output = pool_output_path(config, pool.region_code)
        reads = [str(member_scenario_metrics_path(config, member)) for member in pool.members]
        reads.append(str(paths["source_scenario_manifest_path"]))
        rows.append(
            {
                "label": f"{pool.region_code} pooled scenario metrics {config.period_label}",
                "region_code": pool.region_code,
                "pooled_region": pool.region_code,
                "start_year": config.start_year,
                "end_year": config.end_year,
                "analysis_period": config.analysis_period,
                "status": "planned",
                "action": "overwrite" if output.exists() else "create",
                "reads": reads,
                "writes": str(output),
                "output_csv": str(output),
                "build_manifest": str(paths["build_manifest_path"]),
                "scenario_manifest": str(paths["scenario_manifest_path"]),
                "expected_columns": SCENARIO_METRIC_COLUMNS,
            }
        )
    return rows


def pool_manifest_path(config: PoolConfig) -> Path:
    """Return the pooled-region build manifest path."""

    return _case_paths(config)["build_manifest_path"]


def build_pooled_outputs(config: PoolConfig) -> Path:
    """Build configured pooled-region scenario-metric CSVs."""

    rows: list[dict[str, object]] = []
    scenario_rows: list[dict[str, object]] = []
    for pool in config.pools:
        started = time.time()
        try:
            output, pool_scenario_rows, row = _build_pool(config, pool)
            row["elapsed_seconds"] = round(time.time() - started, 3)
        except Exception as exc:  # noqa: BLE001
            row = _pool_manifest_row(config, pool, status="error", reason=str(exc))
            pool_scenario_rows = []
        rows.append(row)
        scenario_rows.extend(pool_scenario_rows)

    paths = _case_paths(config)
    paths["build_manifest_path"].parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=POOL_BUILD_MANIFEST_COLUMNS).to_csv(
        paths["build_manifest_path"],
        index=False,
    )
    pd.DataFrame(scenario_rows, columns=SCENARIO_MANIFEST_COLUMNS).to_csv(
        paths["scenario_manifest_path"],
        index=False,
    )
    errors = [row for row in rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"Pooled scenario-metric build had {len(errors)} error(s). See {paths['build_manifest_path']}.")
    return paths["build_manifest_path"]


def member_scenario_metrics_path(config: PoolConfig, member: str) -> Path:
    """Return one member BA scenario-metrics path."""

    return (
        config.scenario_metrics_root
        / f"{safe_slug(member)}_{config.source_bundle}_{config.period_label}_scenario_metrics.csv"
    )


def pool_output_path(config: PoolConfig, region_code: str) -> Path:
    """Return one pooled-region output path."""

    return (
        _case_paths(config)["output_dir"]
        / f"{safe_slug(region_code)}_{config.source_bundle}_{config.period_label}_scenario_metrics.csv"
    )


def _build_pool(
    config: PoolConfig,
    pool: PoolRegion,
) -> tuple[Path, list[dict[str, object]], dict[str, object]]:
    frames = {
        member: _read_member_frame(member_scenario_metrics_path(config, member), member)
        for member in pool.members
    }
    installed_name = installed_scenario_name(config.generator_set, pool.region_code)
    installed_times = _validate_installed_alignment(pool, frames, installed_name)
    capacity, scenarios = _read_pooled_capacity(config, pool)
    installed = _pool_installed_ingredients(frames, installed_times, installed_name)
    installed_capacity = capacity[capacity["scenario"].eq(installed_name)]
    if installed_capacity.empty:
        raise ValueError(f"{pool.region_code} is missing {installed_name} pooled capacity metadata.")
    installed_wind_mw = float(installed_capacity.iloc[0]["wind_installed_mw"])
    installed_solar_mw = float(installed_capacity.iloc[0]["solar_installed_mw"])

    base = pd.DataFrame({"time_utc": installed_times, "load_mw": installed["load_mw"].to_numpy(dtype=float)})
    if installed_wind_mw > 0:
        base["wind_cf"] = installed["wind_mw"].to_numpy(dtype=float) / installed_wind_mw
    if installed_solar_mw > 0:
        base["solar_cf"] = installed["solar_mw"].to_numpy(dtype=float) / installed_solar_mw

    pooled = base.merge(capacity, how="cross")
    if pooled[["wind_installed_mw", "solar_installed_mw", "total_renew_installed_mw"]].isna().any().any():
        raise ValueError(f"{pool.region_code} pooled capacity metadata is incomplete.")
    if "wind_cf" in pooled.columns:
        pooled["wind_mw"] = pooled["wind_cf"] * pooled["wind_installed_mw"]
    if "solar_cf" in pooled.columns:
        pooled["solar_mw"] = pooled["solar_cf"] * pooled["solar_installed_mw"]
    renewable_mw = pooled.reindex(columns=["wind_mw", "solar_mw"]).sum(axis=1, min_count=1)
    pooled["renew_cf_equiv"] = np.where(
        pooled["total_renew_installed_mw"] > 0,
        renewable_mw / pooled["total_renew_installed_mw"],
        np.nan,
    )
    if pooled["load_mw"].notna().any():
        pooled["net_load_mw"] = pooled["load_mw"] - renewable_mw.fillna(0.0)
    output = pool_output_path(config, pool.region_code)
    output.parent.mkdir(parents=True, exist_ok=True)
    out = pooled.loc[:, [column for column in SCENARIO_METRIC_COLUMNS if column in pooled.columns]].dropna(
        axis=1,
        how="all",
    )
    out.to_csv(output, index=False, date_format="%Y-%m-%dT%H:%M:%SZ")
    scenario_rows = _pool_scenario_rows(config, pool, output, capacity, out)
    row = _pool_manifest_row(
        config,
        pool,
        status="ok",
        reason="",
        output_path=output,
        scenarios="|".join(out["scenario"].drop_duplicates().astype(str)),
        rows_written=len(out),
    )
    return output, scenario_rows, row


def _read_member_frame(path: Path, member: str) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Missing pooled-region member scenario metrics for {member}: {path}")
    frame = pd.read_csv(path)
    required = {"time_utc", "scenario"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    ingredient_columns = ("load_mw", "wind_mw", "solar_mw")
    present_ingredients = [column for column in ingredient_columns if column in frame.columns]
    if not present_ingredients:
        raise ValueError(f"{path} is missing all poolable ingredient columns: load_mw, wind_mw, solar_mw")
    out = frame.loc[:, ["time_utc", "scenario", *present_ingredients]].copy()
    out["time_utc"] = pd.to_datetime(out["time_utc"], errors="coerce", utc=True)
    out["scenario"] = out["scenario"].astype(str)
    for column in present_ingredients:
        out[column] = pd.to_numeric(out[column], errors="coerce")
    if out[["time_utc", *present_ingredients]].isna().any().any():
        raise ValueError(f"{path} contains invalid timestamps or numeric values.")
    for column in ingredient_columns:
        if column not in out.columns:
            out[column] = np.nan
    duplicate_count = int(out.duplicated(["time_utc", "scenario"]).sum())
    if duplicate_count:
        raise ValueError(f"{path} has {duplicate_count} duplicate time_utc/scenario row(s).")
    return out.loc[:, ["time_utc", "scenario", *ingredient_columns]].sort_values(
        ["time_utc", "scenario"]
    ).reset_index(drop=True)


def _validate_installed_alignment(
    pool: PoolRegion,
    frames: dict[str, pd.DataFrame],
    installed_name: str,
) -> pd.DatetimeIndex:
    if not frames:
        raise ValueError(f"{pool.region_code} has no member BAs.")
    member_times: dict[str, pd.DatetimeIndex] = {}
    for member, frame in frames.items():
        installed = frame.loc[frame["scenario"].eq(installed_name), ["time_utc"]].reset_index(drop=True)
        if installed.empty:
            raise ValueError(f"{pool.region_code} member {member} has no {installed_name} scenario rows.")
        member_times[member] = pd.DatetimeIndex(installed["time_utc"]).sort_values()
    common_times: pd.DatetimeIndex | None = None
    for candidate in member_times.values():
        common_times = candidate if common_times is None else common_times.intersection(candidate)
    if common_times is None or common_times.empty:
        raise ValueError(f"{pool.region_code} has no {installed_name} timestamps.")
    common_times = common_times.sort_values()
    for member, candidate in member_times.items():
        dropped_times = candidate.difference(common_times).sort_values()
        non_feb29 = dropped_times[~((dropped_times.month == 2) & (dropped_times.day == 29))]
        if len(non_feb29):
            first = non_feb29[0].isoformat()
            raise ValueError(
                f"{pool.region_code} member {member} has {len(dropped_times)} {installed_name} timestamp(s) "
                f"outside the common member index; first non-Feb-29 timestamp: {first}."
            )
    return common_times


def _read_pooled_capacity(config: PoolConfig, pool: PoolRegion) -> tuple[pd.DataFrame, list[str]]:
    path = _case_paths(config)["source_scenario_manifest_path"]
    if not path.exists():
        raise FileNotFoundError(f"Missing member scenario manifest for pooled capacity metadata: {path}")
    frame = pd.read_csv(path)
    required = {"ba", "scenario", "wind_installed_mw", "solar_installed_mw", "total_renew_installed_mw"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    frame["ba"] = frame["ba"].astype(str)
    frame["scenario"] = frame["scenario"].astype(str)
    subset = frame[frame["ba"].isin(pool.members)].copy()
    missing_members = sorted(set(pool.members) - set(subset["ba"]))
    if missing_members:
        raise ValueError(f"{pool.region_code} is missing member capacity metadata: {', '.join(missing_members)}")
    for column in ("wind_installed_mw", "solar_installed_mw", "total_renew_installed_mw"):
        subset[column] = pd.to_numeric(subset[column], errors="coerce")
    if subset[["wind_installed_mw", "solar_installed_mw", "total_renew_installed_mw"]].isna().any().any():
        raise ValueError(f"{path} contains invalid pooled capacity metadata for {pool.region_code}.")

    installed_name = installed_scenario_name(config.generator_set, pool.region_code)
    installed_subset = subset[subset["scenario"].eq(installed_name)].copy()
    missing_installed = sorted(set(pool.members) - set(installed_subset["ba"]))
    if missing_installed:
        raise ValueError(
            f"{pool.region_code} is missing installed-capacity metadata: {', '.join(missing_installed)}"
        )
    wind = float(installed_subset["wind_installed_mw"].sum())
    solar = float(installed_subset["solar_installed_mw"].sum())
    capacity = _pool_capacity_scenarios(config, wind, solar, installed_name)
    return capacity, capacity["scenario"].astype(str).tolist()


def _pool_capacity_scenarios(
    config: PoolConfig,
    wind_installed_mw: float,
    solar_installed_mw: float,
    installed_name: str,
) -> pd.DataFrame:
    wind_actual = float(wind_installed_mw)
    solar_actual = float(solar_installed_mw)
    total_actual = wind_actual + solar_actual
    rows: list[dict[str, float | str]] = []
    if config.include_eia860_operable:
        rows.append(
            {
                "scenario": installed_name,
                "wind_installed_mw": wind_actual,
                "solar_installed_mw": solar_actual,
                "total_renew_installed_mw": total_actual,
            }
        )
    if total_actual > 0:
        if wind_actual > 0 and solar_actual > 0:
            shares = config.split_wind_shares
        elif wind_actual > 0:
            shares = (1.0,)
        else:
            shares = (0.0,)
        seen = {str(row["scenario"]) for row in rows}
        for share in shares:
            scenario = _pool_split_scenario_name(float(share))
            if scenario in seen:
                continue
            wind = total_actual * float(share)
            solar = total_actual - wind
            rows.append(
                {
                    "scenario": scenario,
                    "wind_installed_mw": wind,
                    "solar_installed_mw": solar,
                    "total_renew_installed_mw": total_actual,
                }
            )
            seen.add(scenario)
    if not rows:
        raise ValueError("Pool capacity scenario generation produced no scenarios.")
    return pd.DataFrame(rows)


def _pool_split_scenario_name(wind_share: float) -> str:
    wind_pct = int(round(float(wind_share) * 100))
    solar_pct = int(round((1.0 - float(wind_share)) * 100))
    return f"split_w{wind_pct:02d}_s{solar_pct:02d}"


def _pool_installed_ingredients(
    frames: dict[str, pd.DataFrame],
    installed_times: pd.DatetimeIndex,
    installed_name: str,
) -> pd.DataFrame:
    pooled = pd.DataFrame(index=installed_times)
    for column in ("load_mw", "wind_mw", "solar_mw"):
        member_columns = [
            frame[frame["scenario"].eq(installed_name)]
            .set_index("time_utc")[column]
            .reindex(installed_times)
            for frame in frames.values()
        ]
        pooled[column] = pd.concat(member_columns, axis=1).sum(axis=1, min_count=1)
    return pooled


def _pool_scenario_rows(
    config: PoolConfig,
    pool: PoolRegion,
    output_path: Path,
    capacity: pd.DataFrame,
    hourly: pd.DataFrame,
) -> list[dict[str, object]]:
    counts = hourly.groupby("scenario").size().to_dict()
    rows: list[dict[str, object]] = []
    for row in capacity.itertuples(index=False):
        total = float(row.total_renew_installed_mw)
        wind = float(row.wind_installed_mw)
        solar = float(row.solar_installed_mw)
        rows.append(
            {
                "ba": pool.region_code,
                "analysis_period": config.analysis_period,
                "source_bundle": config.source_bundle,
                "start_year": config.start_year,
                "end_year": config.end_year,
                "wind_loss_pct": config.wind_loss_pct,
                "solar_loss_pct": config.solar_loss_pct,
                "scenario": str(row.scenario),
                "wind_installed_mw": wind,
                "solar_installed_mw": solar,
                "total_renew_installed_mw": total,
                "wind_share": float(wind / total) if total > 0 else np.nan,
                "solar_share": float(solar / total) if total > 0 else np.nan,
                "resource_mix": _resource_mix(wind, solar),
                "rows_written": int(counts.get(str(row.scenario), 0)),
                "output_path": str(output_path),
            }
        )
    return rows


def _pool_manifest_row(
    config: PoolConfig,
    pool: PoolRegion,
    *,
    status: str,
    reason: str,
    output_path: Path | None = None,
    scenarios: str = "",
    rows_written: int = 0,
) -> dict[str, object]:
    paths = _case_paths(config)
    return {
        "pooled_region": pool.region_code,
        "source_bundle": config.source_bundle,
        "start_year": config.start_year,
        "end_year": config.end_year,
        "status": status,
        "skip_or_failure_reason": reason,
        "member_bas": "|".join(pool.members),
        "scenarios_written": scenarios,
        "rows_written": rows_written,
        "input_dir": str(config.scenario_metrics_root),
        "output_path": str(output_path or pool_output_path(config, pool.region_code)),
        "build_manifest_path": str(paths["build_manifest_path"]),
        "scenario_manifest_path": str(paths["scenario_manifest_path"]),
        "elapsed_seconds": "",
    }


def _case_paths(config: PoolConfig) -> dict[str, Path]:
    output_dir = (
        config.output_root
        / "mixed"
        / config.source_bundle
        / config.generator_set
        / config.renewable_model_case
    )
    return {
        "output_dir": output_dir,
        "build_manifest_path": output_dir / f"pool_build_manifest_{config.source_bundle}_{config.period_label}.csv",
        "scenario_manifest_path": output_dir / f"pool_scenarios_{config.source_bundle}_{config.period_label}.csv",
        "source_scenario_manifest_path": config.scenario_metrics_root
        / f"scenario_manifest_{config.source_bundle}_{config.period_label}.csv",
    }


def _parse_pool_region(raw: object) -> PoolRegion:
    if not isinstance(raw, dict):
        raise ConfigError("pools entries must be mappings.")
    region_code = str(raw.get("region_code", "")).strip().upper()
    members = tuple(str(value).strip().upper() for value in raw.get("members", []) if str(value).strip())
    if not region_code:
        raise ConfigError("Each pool requires region_code.")
    if not members:
        raise ConfigError(f"Pool {region_code} requires at least one member.")
    return PoolRegion(region_code=region_code, members=members)


def _required_list(data: dict[str, Any], key: str) -> list[object]:
    raw = data.get(key)
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"{key} must be a non-empty list.")
    return raw


def _resolve_pool_path(raw: object, base_dir: Path, *, default: Path) -> Path:
    if raw in (None, ""):
        return default
    path = resolve_path(str(raw), base_dir)
    return path or default


def _resource_mix(wind_mw: float, solar_mw: float) -> str:
    has_wind = float(wind_mw) > 0
    has_solar = float(solar_mw) > 0
    if has_wind and has_solar:
        return "mixed"
    if has_wind:
        return "wind_only"
    if has_solar:
        return "solar_only"
    return "none"
