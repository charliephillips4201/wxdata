"""Command line interface for wxdata."""

from __future__ import annotations

import argparse
from pathlib import Path

from wxdata.ba_weather import (
    aggregate_load_weather,
)
from wxdata.batch import (
    aggregate_load_weather_for_set,
    clean_load_actuals_for_set,
    cleaned_load_actuals_manifest_path_for_set,
    ConfigSet,
    compute_site_cf_for_set,
    compute_weighted_cf_for_set,
    download_eia_actuals_for_set,
    download_site_weather_for_set,
    eia_actuals_manifest_path_for_set,
    forecast_load_for_set,
    load_config_set,
    load_weather_manifest_path_for_set,
    load_forecast_manifest_path_for_set,
    planned_clean_load_actuals_for_set,
    planned_eia_actuals_for_set,
    planned_load_weather_for_set,
    planned_load_forecasts_for_set,
    planned_site_cf_for_set,
    planned_site_weather_downloads_for_set,
    planned_weighted_cf_for_set,
    site_cf_manifest_path_for_set,
    site_weather_manifest_path_for_set,
    weighted_cf_manifest_path_for_set,
)
from wxdata.config import load_config, load_county_weather_config
from wxdata.deps import dependency_status
from wxdata.county_weather import (
    county_weather_manifest_path,
    download_county_weather,
    planned_county_weather_downloads,
)
from wxdata.eia import download_eia_actuals
from wxdata.load import (
    forecast_load,
)
from wxdata.load_settings import load_local_timezone
from wxdata.net_load import (
    build_net_load_outputs,
    load_net_load_config,
    net_load_manifest_path,
    planned_net_load_builds,
)
from wxdata.pool import (
    build_pooled_outputs,
    load_pool_config,
    planned_pool_builds,
    pool_manifest_path,
)
from wxdata.state_metrics import (
    build_state_metric_outputs,
    load_state_metrics_config,
    planned_state_metric_builds,
    state_metrics_manifest_path,
)
from wxdata.publication_verification import (
    PublicationVerificationOptions,
    write_publication_verification,
)
from wxdata.rev_cf import compute_site_cf
from wxdata.reporting import print_standard_plan, print_written_manifest
from wxdata.resource_registry import write_source_reference_csv
from wxdata.site_weather import download_site_weather
from wxdata.weighted_cf import compute_weighted_cf


def cmd_deps(args: argparse.Namespace) -> int:
    status = dependency_status()
    for name, available in status.items():
        marker = "ok" if available else "missing"
        print(f"{name}: {marker}")
    return 0 if all(status.values()) else 1


def cmd_sources_reference(args: argparse.Namespace) -> int:
    output = write_source_reference_csv(args.output)
    print(f"Wrote source reference to {output}")
    return 0


def _parse_year_filter(raw: str | None) -> set[int] | None:
    if not raw:
        return None
    years: set[int] = set()
    for part in str(raw).split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            start, end = token.split("-", 1)
            years.update(range(int(start), int(end) + 1))
        else:
            years.add(int(token))
    return years


def cmd_forecast_run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    _apply_sam_file_overrides(config, args)
    dry_run = (
        False
        if getattr(args, "execute", False)
        else getattr(args, "dry_run", False) or config.dry_run
    )
    if dry_run:
        print("Forecast run dry run")
        print(f"  Config: {args.config}")
        print(f"  Region: {config.region_code}")
        print(f"  Local data root: {config.local_data_root}")
        _print_actuals_plan(config, args)
        _print_load_weather_plan(config, args)
        _print_site_weather_download_plan(config, args)
        _print_site_cf_plan(config, args)
        _print_weighted_cf_plan(config, args)
        _print_load_forecast_plan(config, args)
        return 0
    actuals_manifest = download_eia_actuals(config)
    print_written_manifest(actuals_manifest, label="EIA actuals")
    load_weather_manifest = aggregate_load_weather(config)
    print_written_manifest(load_weather_manifest, label="BA weather")
    site_weather_manifest = download_site_weather(config)
    print_written_manifest(site_weather_manifest, label="site weather")
    site_cf_manifest = compute_site_cf(config)
    print_written_manifest(site_cf_manifest, label="site CF")
    weighted_cf_manifest = compute_weighted_cf(config)
    print_written_manifest(weighted_cf_manifest, label="weighted CF")
    load_manifest = forecast_load(config)
    print_written_manifest(load_manifest, label="load forecast")
    return 0


def _as_year_tuple(raw: object, fallback: tuple[int, ...]) -> tuple[int, ...]:
    if raw in (None, ""):
        return fallback
    if isinstance(raw, int):
        return (raw,)
    if isinstance(raw, (list, tuple)):
        return tuple(int(value) for value in raw)
    return (int(raw),)


def _settings_section(config, key: str) -> dict:
    value = config.settings.get(key, {})
    return value if isinstance(value, dict) else {}


def _eia_year_from_generator_source(raw: object, default: int = 2022) -> int:
    text = str(raw or "")
    parts = text.split("_")
    for part in reversed(parts):
        if part.isdigit():
            return int(part)
    return default


def _publication_options_from_config(
    config,
    *,
    project_root: Path,
    output_dir: Path,
    compare_dir: Path | None,
    input_source: str,
) -> PublicationVerificationOptions:
    plots = _settings_section(config, "plots")
    load = _settings_section(config, "load")
    renewables = _settings_section(config, "renewables")
    first_window = config.source_windows[0]
    load_years = _as_year_tuple(load.get("tell_training_years"), config.target_years)

    return PublicationVerificationOptions(
        project_root=project_root,
        output_dir=output_dir,
        compare_dir=compare_dir,
        input_source=input_source,
        display_label=str(plots.get("publication_display_label") or plots.get("display_label") or config.region_code),
        generation_ba_code=str(plots.get("generation_ba_code") or config.region_code),
        load_ba_code=str(plots.get("load_ba_code") or config.region_code),
        eia_year=_eia_year_from_generator_source(renewables.get("generator_source")),
        focus_year=int(plots.get("focus_year") or max(config.target_years)),
        renewable_validation_years=_as_year_tuple(plots.get("renewable_validation_years"), config.target_years),
        load_validation_years=load_years,
        wind_source=str(plots.get("wind_source") or first_window.wind_source),
        solar_source=str(plots.get("solar_source") or first_window.solar_source),
        load_model_tag=str(plots.get("load_model_tag") or first_window.load_weather_source),
        window_start=str(plots.get("window_start") or "2022-01-01 00:00:00"),
        window_end=str(plots.get("window_end") or "2022-01-31 23:59:59"),
        window_title=str(plots["window_title"]) if plots.get("window_title") else None,
        display_timezone=str(
            plots.get("display_timezone")
            or load_local_timezone(config)
        ),
        load_duration_year=int(plots.get("load_duration_year") or max(config.target_years)),
    )


def cmd_plots_publication_verification(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    project_root = Path(args.project_root).resolve() if args.project_root else Path.cwd().resolve()
    output_dir = (
        Path(args.output_dir).resolve()
        if args.output_dir
        else project_root / "analysis_outputs" / "publication_verification_new" / config.region_code.lower()
    )
    compare_dir = Path(args.compare_dir).resolve() if args.compare_dir else None
    options = _publication_options_from_config(
        config,
        project_root=project_root,
        output_dir=output_dir,
        compare_dir=compare_dir,
        input_source=args.input_source,
    )
    result = write_publication_verification(config, options)
    print(f"Wrote publication verification outputs to {result.output_dir}")
    print(f"Wrote output manifest to {result.manifest_path}")
    if result.parity_report_path:
        print(f"Wrote parity report to {result.parity_report_path}")
    return 0


def cmd_net_load_build(args: argparse.Namespace) -> int:
    config = load_net_load_config(args.config)
    years = _parse_year_filter(getattr(args, "years", None))
    dry_run = False if args.execute else args.dry_run or config.dry_run
    if dry_run:
        print_standard_plan(
            title="Net-load build dry run",
            config_path=args.config,
            region_code="NET_LOAD",
            local_data_root=config.local_data_root,
            manifest_path=net_load_manifest_path(config, years=years),
            rows=planned_net_load_builds(config, years=years),
            years=years,
            nothing_message="Nothing was built. Add --execute to run this plan.",
        )
        return 0
    manifest = build_net_load_outputs(config, years=years)
    print_written_manifest(manifest, label="net-load")
    return 0


def cmd_pool_build(args: argparse.Namespace) -> int:
    config = load_pool_config(args.config)
    dry_run = False if args.execute else args.dry_run or config.dry_run
    if dry_run:
        print_standard_plan(
            title="Pooled scenario-metrics build dry run",
            config_path=args.config,
            region_code="POOL",
            local_data_root=config.local_data_root,
            manifest_path=pool_manifest_path(config),
            rows=planned_pool_builds(config),
            years=set(range(config.start_year, config.end_year + 1)),
            nothing_message="Nothing was pooled. Add --execute to run this plan.",
        )
        return 0
    manifest = build_pooled_outputs(config)
    print_written_manifest(manifest, label="pooled scenario metrics")
    return 0


def cmd_state_build(args: argparse.Namespace) -> int:
    config = load_state_metrics_config(args.config)
    years = _parse_year_filter(getattr(args, "years", None))
    dry_run = False if args.execute else args.dry_run or config.dry_run
    if dry_run:
        print_standard_plan(
            title="State scenario-metrics build dry run",
            config_path=args.config,
            region_code="STATE",
            local_data_root=config.local_data_root,
            manifest_path=state_metrics_manifest_path(config, years=years),
            rows=planned_state_metric_builds(config, years=years),
            years=years,
            nothing_message="Nothing was built. Add --execute to run this plan.",
        )
        return 0
    manifest = build_state_metric_outputs(config, years=years)
    print_written_manifest(manifest, label="state metrics")
    return 0


def _run_planned_stage(stage: str, args: argparse.Namespace) -> int:
    """Run one named pipeline stage from the command line."""

    if stage == "download_actuals":
        config_set = load_config_set(args.config)
        dry_run = False if args.execute else args.dry_run or any(config.dry_run for config in config_set.configs)
        if dry_run:
            _print_actuals_plan(config_set, args)
            return 0
        manifest = download_eia_actuals_for_set(
            config_set,
            years=_parse_year_filter(getattr(args, "years", None)),
        )
        print_written_manifest(manifest, label="EIA actuals")
        return 0

    if stage == "clean_actuals":
        if args.kind != "load":
            raise SystemExit("clean-actuals currently supports --kind load only.")
        config_set = load_config_set(args.config)
        dry_run = False if args.execute else args.dry_run or any(config.dry_run for config in config_set.configs)
        if dry_run:
            _print_clean_actuals_plan(config_set, args)
            return 0
        manifest = clean_load_actuals_for_set(
            config_set,
            years=_parse_year_filter(getattr(args, "years", None)),
        )
        print_written_manifest(manifest, label="cleaned load actuals")
        return 0

    if stage == "load_forecast":
        config_set = load_config_set(args.config)
        dry_run = False if args.execute else args.dry_run or any(config.dry_run for config in config_set.configs)
        if dry_run:
            _print_load_forecast_plan(config_set, args)
            return 0
        manifest = forecast_load_for_set(
            config_set,
            years=_parse_year_filter(getattr(args, "years", None)),
        )
        print_written_manifest(manifest, label="load forecast")
        return 0

    if stage == "load_weather_aggregate":
        config_set = load_config_set(args.config)
        dry_run = False if args.execute else args.dry_run or any(config.dry_run for config in config_set.configs)
        if dry_run:
            _print_load_weather_plan(config_set, args)
            return 0
        manifest = aggregate_load_weather_for_set(
            config_set,
            years=_parse_year_filter(getattr(args, "years", None)),
        )
        print_written_manifest(manifest, label="BA weather")
        return 0

    if stage in {"site_weather_download", "site_cf", "weighted_cf"}:
        config_set = load_config_set(args.config)
        _apply_sam_file_overrides_to_set(config_set, args)
        dry_run = False if args.execute else args.dry_run or any(config.dry_run for config in config_set.configs)
        if dry_run:
            if stage == "site_weather_download":
                _print_site_weather_download_plan(config_set, args)
                return 0
            if stage == "site_cf":
                _print_site_cf_plan(config_set, args)
                return 0
            if stage == "weighted_cf":
                _print_weighted_cf_plan(config_set, args)
                return 0
        if stage == "site_weather_download":
            manifest = download_site_weather_for_set(
                config_set,
                years=_parse_year_filter(getattr(args, "years", None)),
                hsds_profile=getattr(args, "hsds_profile", None),
                kinds=_parse_kind_filter(getattr(args, "kind", None)),
            )
            print_written_manifest(manifest, label="site weather")
            return 0
        if stage == "site_cf":
            manifest = compute_site_cf_for_set(
                config_set,
                years=_parse_year_filter(getattr(args, "years", None)),
                kinds=_parse_kind_filter(getattr(args, "kind", None)),
            )
            print_written_manifest(manifest, label="site CF")
            return 0
        if stage == "weighted_cf":
            manifest = compute_weighted_cf_for_set(
                config_set,
                years=_parse_year_filter(getattr(args, "years", None)),
                kinds=_parse_kind_filter(getattr(args, "kind", None)),
            )
            print_written_manifest(manifest, label="weighted CF")
            return 0

    config = (
        load_county_weather_config(args.config)
        if stage == "county_weather_download"
        else load_config(args.config)
    )
    _apply_sam_file_overrides(config, args)
    dry_run = False if args.execute else args.dry_run or config.dry_run
    if dry_run:
        if stage == "download_actuals":
            _print_actuals_plan(config, args)
            return 0
        if stage == "county_weather_download":
            _print_county_weather_download_plan(config, args)
            return 0
        if stage == "load_weather_aggregate":
            _print_load_weather_plan(config, args)
            return 0
        if stage == "site_weather_download":
            _print_site_weather_download_plan(config, args)
            return 0
        if stage == "site_cf":
            _print_site_cf_plan(config, args)
            return 0
        if stage == "weighted_cf":
            _print_weighted_cf_plan(config, args)
            return 0
        if stage == "load_forecast":
            _print_load_forecast_plan(config, args)
            return 0
        print(f"{stage}: {config.region_code}")
        return 0
    if stage == "county_weather_download" and not dry_run:
        manifest = download_county_weather(
            config,
            years=_parse_year_filter(getattr(args, "years", None)),
            hsds_profile=getattr(args, "hsds_profile", None),
        )
        print_written_manifest(manifest, label="county weather")
        return 0
    if stage == "site_weather_download" and not dry_run:
        manifest = download_site_weather(
            config,
            years=_parse_year_filter(getattr(args, "years", None)),
            hsds_profile=getattr(args, "hsds_profile", None),
            kinds=_parse_kind_filter(getattr(args, "kind", None)),
        )
        print_written_manifest(manifest, label="site weather")
        return 0
    if stage == "load_weather_aggregate" and not dry_run:
        manifest = aggregate_load_weather(
            config,
            years=_parse_year_filter(getattr(args, "years", None)),
        )
        print_written_manifest(manifest, label="BA weather")
        return 0
    if stage == "site_cf" and not dry_run:
        manifest = compute_site_cf(
            config,
            years=_parse_year_filter(getattr(args, "years", None)),
            kinds=_parse_kind_filter(getattr(args, "kind", None)),
        )
        print_written_manifest(manifest, label="site CF")
        return 0
    if stage == "weighted_cf" and not dry_run:
        manifest = compute_weighted_cf(
            config,
            years=_parse_year_filter(getattr(args, "years", None)),
            kinds=_parse_kind_filter(getattr(args, "kind", None)),
        )
        print_written_manifest(manifest, label="weighted CF")
        return 0
    raise SystemExit(f"Unknown stage: {stage}")


def _print_county_weather_download_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for the national county-weather download."""

    years = _parse_year_filter(getattr(args, "years", None))
    rows = planned_county_weather_downloads(
        config,
        years=years,
        hsds_profile=getattr(args, "hsds_profile", None),
    )
    for row in rows:
        row["label"] = f"{row['source']} county weather {row['year']}"
    print_standard_plan(
        title="County-weather download dry run",
        config_path=args.config,
        region_code=f"{config.region_code} (all U.S. counties)",
        local_data_root=config.local_data_root,
        manifest_path=county_weather_manifest_path(config),
        rows=rows,
        years=years,
        nothing_message="Nothing was downloaded. Add --execute to run this plan.",
    )


def _print_actuals_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for EIA-930 actuals downloads."""

    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    print_standard_plan(
        title="EIA actuals download dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=eia_actuals_manifest_path_for_set(config_set),
        rows=planned_eia_actuals_for_set(
            config_set,
            years=_parse_year_filter(getattr(args, "years", None)),
        ),
        years=_parse_year_filter(getattr(args, "years", None)),
        nothing_message="Nothing was downloaded. Add --execute to run this plan.",
    )


def _print_clean_actuals_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for cleaned EIA-930 load actuals."""

    years = _parse_year_filter(getattr(args, "years", None))
    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    print_standard_plan(
        title="EIA load actuals clean dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=cleaned_load_actuals_manifest_path_for_set(config_set),
        rows=planned_clean_load_actuals_for_set(config_set, years=years),
        years=years,
        nothing_message="Nothing was cleaned. Add --execute to run this plan.",
    )


def _print_load_weather_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for county-to-BA weather aggregation."""

    years = _parse_year_filter(getattr(args, "years", None))
    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    print_standard_plan(
        title="BA-weather aggregate dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=load_weather_manifest_path_for_set(config_set),
        rows=planned_load_weather_for_set(config_set, years=years),
        years=years,
        nothing_message="Nothing was aggregated. Add --execute to run this plan.",
    )


def _print_site_weather_download_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for the BA renewable site-weather download."""

    years = _parse_year_filter(getattr(args, "years", None))
    kinds = _parse_kind_filter(getattr(args, "kind", None))
    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    rows = planned_site_weather_downloads_for_set(
        config_set,
        years=years,
        hsds_profile=getattr(args, "hsds_profile", None),
        kinds=kinds,
    )
    for row in rows:
        row["label"] = f"{row['region_code']} {row['kind']} {row['source']} {row['year']}"
        row["action"] = f"{row['action']}; mapping {row['mapping_status']}"
    print_standard_plan(
        title="Site-weather download dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=site_weather_manifest_path_for_set(config_set),
        rows=rows,
        years=years,
        nothing_message="Nothing was downloaded. Add --execute to run this plan.",
    )


def _print_site_cf_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for site-level reV CF calculation."""

    years = _parse_year_filter(getattr(args, "years", None))
    kinds = _parse_kind_filter(getattr(args, "kind", None))
    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    rows = planned_site_cf_for_set(config_set, years=years, kinds=kinds)
    for row in rows:
        row["label"] = f"{row['region_code']} {row['kind']} CF {row['source']} {row['year']}"
        row["inputs"] = (row["input_h5"], row["sam_file"])
    print_standard_plan(
        title="Site-CF compute dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=site_cf_manifest_path_for_set(config_set),
        rows=rows,
        years=years,
        nothing_message="Nothing was computed. Add --execute to run this plan.",
    )


def _print_weighted_cf_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for BA-level weighted CF calculation."""

    years = _parse_year_filter(getattr(args, "years", None))
    kinds = _parse_kind_filter(getattr(args, "kind", None))
    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    print_standard_plan(
        title="Weighted-CF compute dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=weighted_cf_manifest_path_for_set(config_set),
        rows=planned_weighted_cf_for_set(config_set, years=years, kinds=kinds),
        years=years,
        nothing_message="Nothing was computed. Add --execute to run this plan.",
    )


def _print_load_forecast_plan(config, args: argparse.Namespace) -> None:
    """Print a readable preview for load forecasts."""

    years = _parse_year_filter(getattr(args, "years", None))
    config_set = (
        config
        if isinstance(config, ConfigSet)
        else ConfigSet(label=config.region_code, configs=(config,), is_batch=False)
    )
    print_standard_plan(
        title="Load forecast dry run",
        config_path=args.config,
        region_code=config_set.label,
        local_data_root=config_set.first.local_data_root,
        manifest_path=load_forecast_manifest_path_for_set(config_set),
        rows=planned_load_forecasts_for_set(config_set, years=years),
        years=years,
        nothing_message="Nothing was forecast. Add --execute to run this plan.",
    )


def _add_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true", help="print planned actions without writing data")
    parser.add_argument("--execute", action="store_true", help="override config dry_run for this command")


def _add_year_filter(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--years",
        help="optional comma/range filter, e.g. 2019,2020 or 2019-2021,2023",
    )


def _add_hsds_profile(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--hsds-profile",
        choices=["public", "private", "local"],
        help="override the HSDS profile for this download step",
    )


def _parse_kind_filter(kind: str | None) -> set[str] | None:
    if kind is None:
        return None
    return {kind}


def _add_kind_filter(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--kind",
        choices=["wind", "solar"],
        help="optional site-weather technology filter",
    )


def _add_actuals_clean_kind(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--kind",
        choices=["load"],
        required=True,
        help="actuals series to clean",
    )


def _apply_sam_file_overrides(config, args: argparse.Namespace) -> None:
    """Apply per-command SAM file overrides to the loaded config."""

    overrides = {
        "wind_sam_file": getattr(args, "wind_sam_file", None),
        "solar_sam_file": getattr(args, "solar_sam_file", None),
    }
    overrides = {key: value for key, value in overrides.items() if value}
    if not overrides:
        return
    renewables = config.settings.setdefault("renewables", {})
    if not isinstance(renewables, dict):
        raise SystemExit("Config setting renewables must be a mapping to use SAM file overrides.")
    renewables.update(overrides)


def _apply_sam_file_overrides_to_set(config_set: ConfigSet, args: argparse.Namespace) -> None:
    for config in config_set.configs:
        _apply_sam_file_overrides(config, args)


def _add_sam_file_overrides(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--wind-sam-file",
        help="override renewables.wind_sam_file for this command",
    )
    parser.add_argument(
        "--solar-sam-file",
        help="override renewables.solar_sam_file for this command",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the small wxdata command tree."""

    parser = argparse.ArgumentParser(prog="wxdata")
    subparsers = parser.add_subparsers(dest="command", required=True)

    deps = subparsers.add_parser("deps", help="check runtime dependency imports")
    deps.set_defaults(func=cmd_deps)

    data = subparsers.add_parser("data", help="actuals and source-reference commands")
    data_sub = data.add_subparsers(dest="data_command", required=True)
    download_actuals = data_sub.add_parser("download-actuals")
    _add_config_args(download_actuals)
    _add_year_filter(download_actuals)
    download_actuals.set_defaults(func=lambda args: _run_planned_stage("download_actuals", args))
    clean_actuals = data_sub.add_parser("clean-actuals")
    _add_config_args(clean_actuals)
    _add_year_filter(clean_actuals)
    _add_actuals_clean_kind(clean_actuals)
    clean_actuals.set_defaults(func=lambda args: _run_planned_stage("clean_actuals", args))
    sources = data_sub.add_parser("sources")
    sources.add_argument("--output", default="docs/weather_source_reference.csv")
    sources.set_defaults(func=cmd_sources_reference)

    county_weather = subparsers.add_parser("county-weather", help="county load-weather commands")
    county_sub = county_weather.add_subparsers(dest="county_weather_command", required=True)
    county_download = county_sub.add_parser("download")
    _add_config_args(county_download)
    _add_year_filter(county_download)
    _add_hsds_profile(county_download)
    county_download.set_defaults(func=lambda args: _run_planned_stage("county_weather_download", args))
    county_aggregate = county_sub.add_parser("aggregate")
    _add_config_args(county_aggregate)
    _add_year_filter(county_aggregate)
    county_aggregate.set_defaults(func=lambda args: _run_planned_stage("load_weather_aggregate", args))

    site_weather = subparsers.add_parser("site-weather", help="wind/solar site-weather commands")
    site_weather_sub = site_weather.add_subparsers(dest="site_weather_command", required=True)
    site_download = site_weather_sub.add_parser("download")
    _add_config_args(site_download)
    _add_year_filter(site_download)
    _add_hsds_profile(site_download)
    _add_kind_filter(site_download)
    site_download.set_defaults(func=lambda args: _run_planned_stage("site_weather_download", args))

    rev_cf = subparsers.add_parser("rev-cf", help="site-level reV capacity-factor commands")
    rev_cf_sub = rev_cf.add_subparsers(dest="rev_cf_command", required=True)
    rev_compute = rev_cf_sub.add_parser("compute")
    _add_config_args(rev_compute)
    _add_year_filter(rev_compute)
    _add_kind_filter(rev_compute)
    _add_sam_file_overrides(rev_compute)
    rev_compute.set_defaults(func=lambda args: _run_planned_stage("site_cf", args))

    weighted_cf = subparsers.add_parser("weighted-cf", help="BA weighted capacity-factor commands")
    weighted_cf_sub = weighted_cf.add_subparsers(dest="weighted_cf_command", required=True)
    weighted_compute = weighted_cf_sub.add_parser("compute")
    _add_config_args(weighted_compute)
    _add_year_filter(weighted_compute)
    _add_kind_filter(weighted_compute)
    _add_sam_file_overrides(weighted_compute)
    weighted_compute.set_defaults(func=lambda args: _run_planned_stage("weighted_cf", args))

    load = subparsers.add_parser("load", help="load forecast commands")
    load_sub = load.add_subparsers(dest="load_command", required=True)
    load_fcst = load_sub.add_parser("forecast")
    _add_config_args(load_fcst)
    _add_year_filter(load_fcst)
    load_fcst.set_defaults(func=lambda args: _run_planned_stage("load_forecast", args))

    net_load = subparsers.add_parser("net-load", help="net-load scenario commands")
    net_load_sub = net_load.add_subparsers(dest="net_load_command", required=True)
    net_load_build = net_load_sub.add_parser("build")
    _add_config_args(net_load_build)
    _add_year_filter(net_load_build)
    net_load_build.set_defaults(func=cmd_net_load_build)

    pool = subparsers.add_parser("pool", help="pooled-region scenario commands")
    pool_sub = pool.add_subparsers(dest="pool_command", required=True)
    pool_build = pool_sub.add_parser("build")
    _add_config_args(pool_build)
    pool_build.set_defaults(func=cmd_pool_build)

    state = subparsers.add_parser("state", help="state-level scenario commands")
    state_sub = state.add_subparsers(dest="state_command", required=True)
    state_build = state_sub.add_parser("build")
    _add_config_args(state_build)
    _add_year_filter(state_build)
    state_build.set_defaults(func=cmd_state_build)

    forecast = subparsers.add_parser("forecast", help="forecast commands")
    forecast_sub = forecast.add_subparsers(dest="forecast_command", required=True)
    run = forecast_sub.add_parser("run")
    run.add_argument("--config", required=True)
    run.add_argument("--dry-run", action="store_true", help="print planned actions without writing data")
    run.add_argument("--execute", action="store_true", help="override config dry_run for this command")
    _add_sam_file_overrides(run)
    run.set_defaults(func=cmd_forecast_run)
    plots = subparsers.add_parser("plots", help="plotting commands")
    plots_sub = plots.add_subparsers(dest="plots_command", required=True)
    publication = plots_sub.add_parser("publication-verification")
    publication.add_argument("--config", required=True)
    publication.add_argument(
        "--input-source",
        choices=["wxdata", "reference"],
        default="wxdata",
        help="read wxdata outputs for candidate verification, or explicit reference inputs",
    )
    publication.add_argument("--output-dir")
    publication.add_argument("--compare-dir")
    publication.add_argument("--project-root")
    publication.set_defaults(func=cmd_plots_publication_verification)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
