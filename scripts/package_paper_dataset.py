"""Package BA-period paper data from generated wxdata outputs.

This script does not recreate weather, CF, load, or scenario-metric products. It
collects generated wxdata CSVs into a compact companion dataset layout with
manifest and checksum files for paper review and archival release.

Default behavior is a dry run. Add --execute to write the package.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
PRODUCTS = ("load", "ba_weather", "wind_cf", "solar_cf", "scenario_metrics")
POOLED_SCENARIO_METRICS_PRODUCT = "pooled_scenario_metrics"
SOURCE_INPUT_PRODUCT = "source_input"
LOAD_CLEANED_FILE_RE = re.compile(r"^(?P<ba>.+)_cleaned_load_(?P<year>\d{4})\.csv$")
BA_WEATHER_REQUIRED_COLUMNS = (
    "time_utc",
    "temperature_2m",
    "specifichumidity_2m",
    "windspeed_10m",
    "ghi",
    "relativehumidity_2m",
    "pressure_0m",
)
BA_WEATHER_DISALLOWED_SHORTHAND_COLUMNS = ("temp", "q", "wind", "rh")
HISTORICAL_REGRID_SOURCE_LABELS = ("wtk", "bchrrr", "nsrdb")
HISTORICAL_SOURCE_PARENTS = {
    "wtk": Path("wtk/conus"),
    "bchrrr": Path("wtk/bchrrr/v1.0.0"),
    "nsrdb": Path("nsrdb/GOES/aggregated/v4.0.0"),
}
SAM_CONFIG_PATHS = {
    "wind_gen_standard_no_losses_2": Path("configs/sam/wind_gen_standard_no_losses_2.json"),
    "i_pvwattsv8_single_axis_backtracking_no_losses": Path(
        "configs/sam/i_pvwattsv8_single_axis_backtracking_no_losses.json"
    ),
}
LOAD_FORECAST_CONFIG_PATH = REPO_ROOT / "configs" / "ba" / "all_bas_2007_2023_load.yaml"
SCENARIO_METRIC_METADATA_COLUMNS = (
    "ba_code",
    "metric",
    "scenario",
    "source_path",
    "wind_capacity_mw",
    "solar_capacity_mw",
    "total_capacity_mw",
    "installed_wind_capacity_mw",
    "installed_solar_capacity_mw",
    "installed_total_capacity_mw",
    "ba_type",
    "has_load",
    "has_wind",
    "has_solar",
    "has_renewable",
    "peak_load_mw",
    "average_load_mw",
)
SCENARIO_METRIC_METADATA_CAPACITY_TOLERANCE_MW = 1e-5
BA_MANIFEST_METADATA = {
    "AEC": ("PowerSouth Energy Cooperative", "eastern"),
    "AECI": ("Associated Electric Cooperative, Inc.", "eastern"),
    "AVA": ("Avista Corporation", "western"),
    "AVRN": ("Avangrid Renewables LLC", "western"),
    "AZPS": ("Arizona Public Service Company", "western"),
    "BANC": ("Balancing Authority of Northern California", "western"),
    "BPAT": ("Bonneville Power Administration", "western"),
    "CHPD": ("Public Utility District No. 1 of Chelan County", "western"),
    "CISO": ("California Independent System Operator", "western"),
    "CPLE": ("Duke Energy Progress East", "eastern"),
    "CPLW": ("Duke Energy Progress West", "eastern"),
    "DOPD": ("Public Utility District No. 1 of Douglas County", "western"),
    "DUK": ("Duke Energy Carolinas", "eastern"),
    "EPE": ("El Paso Electric Company", "western"),
    "ERCO": ("Electric Reliability Council of Texas, Inc.", "texas"),
    "FMPP": ("Florida Municipal Power Pool", "eastern"),
    "FPC": ("Duke Energy Florida Inc.", "eastern"),
    "FPL": ("Florida Power & Light Company", "eastern"),
    "GCPD": ("Public Utility District No. 2 of Grant County, Washington", "western"),
    "GRIS": ("Gridforce South", "western"),
    "GVL": ("Gainesville Regional Utilities", "eastern"),
    "GWA": ("NaturEner Power Watch, LLC", "western"),
    "HECO": ("Hawaiian Electric Co Inc", "other"),
    "HST": ("City of Homestead", "eastern"),
    "IID": ("Imperial Irrigation District", "western"),
    "IPCO": ("Idaho Power Company", "western"),
    "ISNE": ("ISO New England Inc.", "eastern"),
    "JEA": ("JEA", "eastern"),
    "LDWP": ("Los Angeles Department of Water and Power", "western"),
    "LGEE": ("Louisville Gas and Electric Company and Kentucky Utilities Company", "eastern"),
    "MISO": ("Midcontinent Independent System Operator, Inc.", "eastern"),
    "MISO_0001": ("MISO subregion 0001", "eastern"),
    "MISO_0004": ("MISO subregion 0004", "eastern"),
    "MISO_0006": ("MISO subregion 0006", "eastern"),
    "MISO_0027": ("MISO subregion 0027", "eastern"),
    "MISO_0035": ("MISO subregion 0035", "eastern"),
    "MISO_8910": ("MISO subregion 8910", "eastern"),
    "MISO_SUBREGION_SUM": ("MISO subregion aggregate", "eastern"),
    "NBSO": ("New Brunswick System Operator", "eastern"),
    "NEVP": ("Nevada Power Company", "western"),
    "NSB": ("New Smyrna Beach Utilities Commission", "eastern"),
    "NWMT": ("NorthWestern Energy", "western"),
    "NYIS": ("New York Independent System Operator", "eastern"),
    "PACE": ("PacifiCorp - East", "western"),
    "PACW": ("PacifiCorp - West", "western"),
    "PGE": ("Portland General Electric Company", "western"),
    "PJM": ("PJM Interconnection, LLC", "eastern"),
    "PNM": ("Public Service Company of New Mexico", "western"),
    "PSCO": ("Public Service Company of Colorado", "western"),
    "PSEI": ("Puget Sound Energy", "western"),
    "SC": ("South Carolina Public Service Authority", "eastern"),
    "SCEG": ("Dominion Energy South Carolina", "eastern"),
    "SCL": ("Seattle City Light", "western"),
    "SEC": ("Seminole Electric Cooperative", "eastern"),
    "SEPA": ("Southeastern Power Administration", "eastern"),
    "SOCO": ("Southern Company Services, Inc. - Transmission", "eastern"),
    "SPA": ("Southwestern Power Administration", "eastern"),
    "SRP": ("Salt River Project", "western"),
    "SWPP": ("Southwest Power Pool", "eastern"),
    "TAL": ("City of Tallahassee", "eastern"),
    "TEC": ("Tampa Electric Company", "eastern"),
    "TEPC": ("Tucson Electric Power Company", "western"),
    "TIDC": ("Turlock Irrigation District", "western"),
    "TPWR": ("City of Tacoma Department of Public Utilities Light Division", "western"),
    "TVA": ("Tennessee Valley Authority", "eastern"),
    "WACM": ("Western Area Power Administration - Rocky Mountain Region", "western"),
    "WALC": ("Western Area Power Administration - Desert Southwest Region", "western"),
    "WAUW": ("Western Area Power Administration UGP West", "western"),
    "WWA": ("NaturEner Wind Watch, LLC", "western"),
}


@dataclass(frozen=True)
class SourceWindow:
    years: tuple[int, ...]
    load_source: str
    wind_source: str
    solar_source: str
    wind_cf_dataset: str
    solar_cf_dataset: str
    climate_model: str | None = None
    source_label: str | None = None


@dataclass(frozen=True)
class PackageConfig:
    config_path: Path
    local_data_root: Path
    output_root: Path
    source_bundle: str
    start_year: int
    end_year: int
    generator_set: str
    wind_cf_dataset: str
    solar_cf_dataset: str
    wind_loss_pct: float
    solar_loss_pct: float
    ba_losses: dict[str, dict[str, float]]
    source_windows: tuple[SourceWindow, ...]
    include_miso_subregion_sum: bool
    miso_subregions: tuple[str, ...]
    ba_exclude: tuple[str, ...]
    renewable_model_case_override: str | None = None

    @property
    def years(self) -> tuple[int, ...]:
        return tuple(range(self.start_year, self.end_year + 1))

    @property
    def period_label(self) -> str:
        return f"{self.start_year}_{self.end_year}"

    @property
    def bundle_label(self) -> str:
        return f"{self.source_bundle}_{self.period_label}"

    @property
    def renewable_model_case(self) -> str:
        if self.renewable_model_case_override:
            return self.renewable_model_case_override
        return (
            f"{self.wind_cf_dataset}__{self.solar_cf_dataset}"
            f"__wind_loss_{loss_case_label(self, 'wind')}"
            f"__solar_loss_{loss_case_label(self, 'solar')}"
        )

    @property
    def scenario_metrics_case_dir(self) -> Path:
        return (
            self.local_data_root
            / "scenario_metrics"
            / "mixed"
            / self.source_bundle
            / self.generator_set
            / self.renewable_model_case
        )

    @property
    def pooled_scenario_metrics_case_dir(self) -> Path:
        return (
            self.local_data_root
            / "pooled_scenario_metrics"
            / "mixed"
            / self.source_bundle
            / self.generator_set
            / self.renewable_model_case
        )

    @property
    def package_data_root(self) -> Path:
        return self.output_root / "data" / self.bundle_label

    @property
    def manifest_root(self) -> Path:
        return self.output_root / "manifests"

    @property
    def source_input_root(self) -> Path:
        return self.output_root / "data" / "source_inputs"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_package_config(args)
    bas = selected_bas(config, args.bas)
    products = selected_products(args.products)

    dataset_rows: list[dict[str, object]] = []
    source_rows: list[dict[str, object]] = []
    checksum_rows: list[dict[str, object]] = []

    if args.execute:
        config.package_data_root.mkdir(parents=True, exist_ok=True)
        config.manifest_root.mkdir(parents=True, exist_ok=True)

    for ba in bas:
        for product in products:
            try:
                result = package_product(config, ba, product, args.execute)
            except Exception as exc:  # pragma: no cover - surfaced in manifest for long runs
                if args.strict:
                    raise
                result = {
                    "dataset": dataset_row(
                        config,
                        ba,
                        product,
                        status="failed",
                        reason=str(exc),
                        output_path=output_path(config, ba, product),
                    ),
                    "sources": [],
                    "checksum": None,
                }
            dataset_rows.append(result["dataset"])
            source_rows.extend(result["sources"])
            if result["checksum"] is not None:
                checksum_rows.append(result["checksum"])

    source_input_results = package_source_inputs(config, bas, args.execute)
    dataset_rows.extend(source_input_results["datasets"])
    source_rows.extend(source_input_results["sources"])
    checksum_rows.extend(source_input_results["checksums"])

    pooled_results = package_pooled_scenario_metrics(config, args.execute)
    dataset_rows.extend(pooled_results["datasets"])
    source_rows.extend(pooled_results["sources"])
    checksum_rows.extend(pooled_results["checksums"])

    print_summary(config, dataset_rows, source_rows, execute=args.execute)

    if args.execute:
        scenario_metric_metadata_records = scenario_metric_metadata_rows(config, bas)
        scenario_metric_metadata_validation = scenario_metric_metadata_validation_rows(config, scenario_metric_metadata_records)
        capacity_rows = capacity_manifest_rows(config, bas, scenario_metric_metadata_records)
        pooled_capacity_rows = pooled_region_capacity_manifest_rows(config)
        pooled_metadata_rows = pooled_region_scenario_metric_metadata_rows(config, pooled_capacity_rows)
        write_csv(dataset_manifest_path(config), dataset_rows)
        write_csv(source_file_manifest_path(config), source_rows)
        write_csv(checksums_manifest_path(config), checksum_rows)
        write_csv(generator_capacity_manifest_path(config), capacity_rows)
        write_csv(config.manifest_root / "eia860_2022_operable_capacity_manifest.csv", validation_capacity_manifest_rows())
        write_csv(scenario_metric_metadata_manifest_path(config), scenario_metric_metadata_records)
        write_csv(scenario_metric_metadata_manifest_validation_path(config), scenario_metric_metadata_validation)
        write_csv(pooled_region_capacity_manifest_path(config), pooled_capacity_rows)
        write_csv(pooled_region_scenario_metric_metadata_manifest_path(config), pooled_metadata_rows)
        write_csv(package_validation_report_path(config), package_validation_rows(config, dataset_rows))
        print(f"Wrote manifests to {config.manifest_root}")
    else:
        print("Dry run only. Add --execute to write package files and manifests.")

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="configs/net_load/all_bas_2007_2023.yaml",
        help="Scenario-metrics config that defines the paper period and source windows.",
    )
    parser.add_argument(
        "--output-root",
        default="paper_data",
        help="Package output root. Defaults to paper_data in the repository.",
    )
    parser.add_argument("--local-data-root", help="Override local_data_root from the config.")
    parser.add_argument("--start-year", type=int, help="Override start_year from the config.")
    parser.add_argument("--end-year", type=int, help="Override end_year from the config.")
    parser.add_argument(
        "--bas",
        nargs="+",
        help="BA codes to package. Defaults to BAs with complete load coverage.",
    )
    parser.add_argument(
        "--products",
        nargs="+",
        choices=PRODUCTS,
        default=list(PRODUCTS),
        help="Products to package.",
    )
    parser.add_argument("--execute", action="store_true", help="Write package files and manifests.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Raise on the first missing or failed product instead of recording a skipped row.",
    )
    return parser.parse_args(argv)


def load_package_config(args: argparse.Namespace) -> PackageConfig:
    config_path = Path(args.config)
    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}

    source_windows = tuple(parse_source_window(entry) for entry in raw.get("source_windows", []))
    if not source_windows:
        raise ValueError(f"No source_windows found in {config_path}")

    start_year = int(args.start_year or raw.get("start_year") or min_year(source_windows))
    end_year = int(args.end_year or raw.get("end_year") or max_year(source_windows))
    selected_windows = tuple(
        window for window in source_windows if any(start_year <= year <= end_year for year in window.years)
    )
    if not selected_windows:
        raise ValueError(f"No source windows cover {start_year}-{end_year}")

    wind_cf_dataset = str(
        raw.get("wind_cf_dataset")
        or selected_windows[0].wind_cf_dataset
        or "wind_gen_standard_no_losses_2"
    )
    solar_cf_dataset = str(
        raw.get("solar_cf_dataset")
        or selected_windows[0].solar_cf_dataset
        or "i_pvwattsv8_single_axis_backtracking_no_losses"
    )
    miso = raw.get("miso") if isinstance(raw.get("miso"), dict) else {}
    ba_settings = raw.get("bas") if isinstance(raw.get("bas"), dict) else {}

    wind_loss_pct = parse_loss_pct(raw.get("wind_loss_pct", 0.0), field="wind_loss_pct")
    solar_loss_pct = parse_loss_pct(raw.get("solar_loss_pct", 0.0), field="solar_loss_pct")

    return PackageConfig(
        config_path=config_path,
        local_data_root=Path(args.local_data_root or raw.get("local_data_root", "C:/wxdata_local/wxdata")),
        output_root=Path(args.output_root),
        source_bundle=str(raw.get("source_bundle") or derive_source_bundle(selected_windows)),
        start_year=start_year,
        end_year=end_year,
        generator_set=str(raw.get("generator_set", "eia860_2024_operable")),
        wind_cf_dataset=wind_cf_dataset,
        solar_cf_dataset=solar_cf_dataset,
        wind_loss_pct=wind_loss_pct,
        solar_loss_pct=solar_loss_pct,
        ba_losses=parse_ba_losses(raw.get("ba_losses"), global_wind_loss=wind_loss_pct, global_solar_loss=solar_loss_pct),
        source_windows=selected_windows,
        include_miso_subregion_sum=bool(miso.get("include_subregion_sum", False)),
        miso_subregions=tuple(str(value) for value in miso.get("subregions", [])),
        ba_exclude=code_tuple(ba_settings.get("exclude", [])),
        renewable_model_case_override=(
            safe_slug(str(raw["renewable_model_case"]))
            if raw.get("renewable_model_case")
            else None
        ),
    )


def parse_source_window(raw: dict[str, Any]) -> SourceWindow:
    year_start, year_end = raw["years"]
    years = tuple(range(int(year_start), int(year_end) + 1))
    return SourceWindow(
        years=years,
        load_source=str(raw["load_source"]),
        wind_source=str(raw["wind_source"]),
        solar_source=str(raw["solar_source"]),
        wind_cf_dataset=str(raw.get("wind_cf_dataset", "")),
        solar_cf_dataset=str(raw.get("solar_cf_dataset", "")),
        climate_model=str(raw["climate_model"]) if raw.get("climate_model") else None,
        source_label=str(raw["source_label"]) if raw.get("source_label") else None,
    )


def selected_bas(config: PackageConfig, raw_bas: list[str] | None) -> list[str]:
    hard_exclude = set(config.ba_exclude)
    if raw_bas:
        return sorted({ba.strip().upper() for ba in raw_bas if ba.strip() and ba.strip().upper() not in hard_exclude})

    manifest_bas = bas_from_scenario_metrics_manifest(config, hard_exclude)
    if manifest_bas:
        return manifest_bas

    ba_sets: list[set[str]] = []
    for year in config.years:
        window = source_window_for_year(config, year)
        source_name = source_name_for(window.load_source, window)
        parent = config.local_data_root / "ba_load" / source_parent(window.load_source, year, window)
        suffix = f"_{source_name}_{year}.csv"
        bas = {
            path.name[: -len(suffix)]
            for path in parent.glob(f"*{suffix}")
            if path.name.endswith(suffix)
        }
        ba_sets.append(bas)

    discovered = set.intersection(*ba_sets) if ba_sets and all(ba_sets) else set()
    if config.include_miso_subregion_sum:
        discovered.add("MISO_SUBREGION_SUM")
    return sorted(ba for ba in discovered if ba not in hard_exclude)


def bas_from_scenario_metrics_manifest(config: PackageConfig, hard_exclude: set[str]) -> list[str]:
    path = scenario_metrics_build_manifest_path(config)
    if not path.exists():
        return []
    frame = pd.read_csv(path, dtype=str)
    if "ba" not in frame.columns:
        return []
    if "status" in frame.columns:
        frame = frame[frame["status"].astype(str).str.lower() == "ok"].copy()
    bas: list[str] = []
    seen: set[str] = set()
    for value in frame["ba"]:
        ba = str(value).strip().upper()
        if not ba or ba in hard_exclude or ba in seen:
            continue
        seen.add(ba)
        bas.append(ba)
    return bas


def selected_products(raw_products: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(raw_products))


def package_product(
    config: PackageConfig,
    ba: str,
    product: str,
    execute: bool,
) -> dict[str, object]:
    if product == "scenario_metrics":
        return package_scenario_metrics(config, ba, execute)
    if product == "ba_weather" and ba == "MISO_SUBREGION_SUM":
        output = output_path(config, ba, product)
        return skipped_result(config, ba, product, output, "MISO_SUBREGION_SUM has no physical BA weather product", [])

    inputs = input_paths_for_product(config, ba, product)
    output = output_path(config, ba, product)
    missing = [row for row in inputs if not Path(row["source_path"]).exists()]

    if missing and product in {"load", "wind_cf", "solar_cf"}:
        fallback = package_from_scenario_metrics(config, ba, product, execute)
        if fallback is not None:
            return fallback

    if missing:
        return skipped_result(
            config,
            ba,
            product,
            output,
            reason=f"missing {len(missing)} source file(s)",
            sources=inputs,
        )

    if not execute:
        return planned_result(config, ba, product, output, inputs)

    frames = [read_product_csv(Path(row["source_path"]), product) for row in inputs]
    frame = normalize_hourly_frame(pd.concat(frames, ignore_index=True), product)
    write_frame(frame, output)
    return written_result(config, ba, product, output, frame, inputs, method="concatenate_yearly_csvs")


def package_scenario_metrics(config: PackageConfig, ba: str, execute: bool) -> dict[str, object]:
    source = scenario_metrics_source_path(config, ba)
    output = output_path(config, ba, "scenario_metrics")
    source_rows = [source_row(config, ba, "scenario_metrics", None, source, "scenario_metrics_period_csv")]

    if not source.exists():
        return skipped_result(config, ba, "scenario_metrics", output, "missing scenario-metrics period file", source_rows)

    if not execute:
        return planned_result(config, ba, "scenario_metrics", output, source_rows)

    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, output)
    frame = pd.read_csv(output, usecols=["time_utc", "scenario"])
    return written_result(config, ba, "scenario_metrics", output, frame, source_rows, method="copy_period_csv")


def package_pooled_scenario_metrics(config: PackageConfig, execute: bool) -> dict[str, list[dict[str, object]]]:
    dataset_rows: list[dict[str, object]] = []
    source_rows: list[dict[str, object]] = []
    checksum_rows: list[dict[str, object]] = []
    suffix = f"_{config.source_bundle}_{config.period_label}_scenario_metrics.csv"
    sources = sorted(config.pooled_scenario_metrics_case_dir.glob(f"*{suffix}"))
    for source in sources:
        pooled_region = source.name[: -len(suffix)]
        output = pooled_scenario_metrics_output_path(config, pooled_region)
        rows = [
            source_row(
                config,
                pooled_region,
                POOLED_SCENARIO_METRICS_PRODUCT,
                None,
                source,
                "pooled_scenario_metrics_period_csv",
            )
        ]
        if not execute:
            result = planned_result(
                config,
                pooled_region,
                POOLED_SCENARIO_METRICS_PRODUCT,
                output,
                rows,
                method="copy_pooled_period_csv",
            )
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, output)
            frame = pd.read_csv(output, usecols=["time_utc", "scenario"])
            result = written_result(
                config,
                pooled_region,
                POOLED_SCENARIO_METRICS_PRODUCT,
                output,
                frame,
                rows,
                method="copy_pooled_period_csv",
            )
        dataset_rows.append(result["dataset"])
        source_rows.extend(result["sources"])
        if result["checksum"] is not None:
            checksum_rows.append(result["checksum"])
    return {"datasets": dataset_rows, "sources": source_rows, "checksums": checksum_rows}


def pooled_scenario_metrics_output_path(config: PackageConfig, pooled_region: str) -> Path:
    return (
        config.package_data_root
        / "pooled_scenario_metrics"
        / f"{pooled_region}_{config.source_bundle}_{config.period_label}_scenario_metrics.csv"
    )


def package_from_scenario_metrics(
    config: PackageConfig,
    ba: str,
    product: str,
    execute: bool,
) -> dict[str, object] | None:
    source = scenario_metrics_source_path(config, ba)
    if not source.exists():
        return None

    output = output_path(config, ba, product)
    installed_scenario = installed_scenario_name(config.generator_set, ba)
    source_rows = [source_row(config, ba, product, None, source, "scenario_metrics_installed")]
    value_column = product_column(product)
    source_columns = set(pd.read_csv(source, nrows=0).columns)
    if value_column not in source_columns:
        return None

    if not execute:
        return planned_result(config, ba, product, output, source_rows, method="from_scenario_metrics_installed")

    usecols = ["time_utc", "scenario", value_column]
    frame = pd.read_csv(source, usecols=usecols)
    frame = frame.loc[frame["scenario"] == installed_scenario, ["time_utc", value_column]].copy()
    if frame.empty:
        raise ValueError(f"{source} does not contain required scenario {installed_scenario!r}.")
    frame = normalize_hourly_frame(frame, product)
    write_frame(frame, output)
    return written_result(config, ba, product, output, frame, source_rows, method="from_scenario_metrics_installed")


def installed_scenario_name(generator_set: str, ba: str) -> str:
    parts = str(generator_set).split("_")
    if len(parts) < 3 or parts[0] != "eia860" or not parts[1].isdigit():
        raise ValueError(
            "Installed-capacity scenarios require a generator_set like "
            f"'eia860_2024_operable', got {generator_set!r}."
        )
    return f"installed_{parts[1]}"


def input_paths_for_product(config: PackageConfig, ba: str, product: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for year in config.years:
        window = source_window_for_year(config, year)
        if ba == "MISO_SUBREGION_SUM" and product == "load":
            for subregion in config.miso_subregions:
                rows.append(
                    source_row(
                        config,
                        ba,
                        product,
                        year,
                        load_csv_path(config, subregion, year, window),
                        f"sum_subregion_load:{subregion}",
                    )
                )
            continue
        if product == "load":
            path = load_csv_path(config, ba, year, window)
        elif product == "ba_weather":
            path = ba_weather_csv_path(config, ba, year, window)
        elif product in {"wind_cf", "solar_cf"}:
            kind = product.removesuffix("_cf")
            path = weighted_cf_csv_path(config, ba, year, window, kind)
        else:
            raise ValueError(f"Unsupported product: {product}")
        rows.append(source_row(config, ba, product, year, path, "yearly_csv"))
    return rows


def read_product_csv(path: Path, product: str) -> pd.DataFrame:
    if product == "ba_weather":
        frame = pd.read_csv(path)
        validate_ba_weather_schema(frame, path)
        return frame
    column = product_column(product)
    return pd.read_csv(path, usecols=["time_utc", column])


def normalize_hourly_frame(frame: pd.DataFrame, product: str) -> pd.DataFrame:
    if product == "ba_weather":
        normalized = frame.copy()
        validate_ba_weather_schema(normalized, "BA weather frame")
        if "time_utc" not in normalized.columns:
            raise ValueError("BA weather frame is missing time_utc")
        normalized["_time"] = pd.to_datetime(normalized["time_utc"], utc=True)
        normalized = normalized.sort_values("_time")
        normalized["time_utc"] = normalized["_time"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        normalized = normalized.drop(columns=["_time"])
        return normalized.loc[:, BA_WEATHER_REQUIRED_COLUMNS]
    column = product_column(product)
    normalized = frame.loc[:, ["time_utc", column]].copy()
    normalized["_time"] = pd.to_datetime(normalized["time_utc"], utc=True)
    if product == "load" and normalized.duplicated("_time").any():
        normalized = normalized.groupby("_time", as_index=False)[column].sum()
        normalized["time_utc"] = normalized["_time"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        normalized = normalized.sort_values("_time")
    normalized["time_utc"] = pd.to_datetime(normalized["time_utc"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return normalized.loc[:, ["time_utc", column]]


def write_frame(frame: pd.DataFrame, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False)


def validate_ba_weather_schema(frame: pd.DataFrame, label: object) -> None:
    missing = [column for column in BA_WEATHER_REQUIRED_COLUMNS if column not in frame.columns]
    shorthand = [column for column in BA_WEATHER_DISALLOWED_SHORTHAND_COLUMNS if column in frame.columns]
    if missing or shorthand:
        details = []
        if missing:
            details.append(f"missing required native columns: {', '.join(missing)}")
        if shorthand:
            details.append(f"contains disallowed shorthand columns: {', '.join(shorthand)}")
        raise ValueError(f"{label} has invalid BA weather schema; " + "; ".join(details))


def load_csv_path(config: PackageConfig, ba: str, year: int, window: SourceWindow) -> Path:
    source_name = source_name_for(window.load_source, window)
    return (
        config.local_data_root
        / "ba_load"
        / source_parent(window.load_source, year, window, source_label=source_name)
        / f"{ba}_{source_name}_{year}.csv"
    )


def ba_weather_csv_path(config: PackageConfig, ba: str, year: int, window: SourceWindow) -> Path:
    source_name = source_name_for(window.load_source, window)
    return (
        config.local_data_root
        / "ba_weather"
        / source_parent(window.load_source, year, window, source_label=source_name)
        / f"{ba}_{source_name}_{year}.csv"
    )


def weighted_cf_csv_path(
    config: PackageConfig,
    ba: str,
    year: int,
    window: SourceWindow,
    kind: str,
) -> Path:
    source = window.wind_source if kind == "wind" else window.solar_source
    source_name = source_name_for(source, window)
    if kind == "wind":
        dataset = window.wind_cf_dataset or config.wind_cf_dataset
    else:
        dataset = window.solar_cf_dataset or config.solar_cf_dataset
    return (
        config.local_data_root
        / "ba_cf"
        / source_parent(source, year, window, source_label=source_name)
        / config.generator_set
        / dataset
        / f"{ba}_{kind}_{source_name}_{year}.csv"
    )


def scenario_metrics_source_path(config: PackageConfig, ba: str) -> Path:
    return (
        config.scenario_metrics_case_dir
        / f"{scenario_metrics_source_file_ba(ba)}_{config.source_bundle}_{config.start_year}_{config.end_year}_scenario_metrics.csv"
    )


def scenario_metrics_source_file_ba(ba: str) -> str:
    if ba == "MISO_SUBREGION_SUM":
        return "MISO_SUM"
    return ba


def scenario_metrics_build_manifest_path(config: PackageConfig) -> Path:
    return config.scenario_metrics_case_dir / f"scenario_metrics_build_manifest_{config.source_bundle}_{config.period_label}.csv"


def scenario_metrics_scenario_manifest_path(config: PackageConfig) -> Path:
    return config.scenario_metrics_case_dir / f"scenario_manifest_{config.source_bundle}_{config.period_label}.csv"


def output_path(config: PackageConfig, ba: str, product: str) -> Path:
    product_dir = {
        "load": "ba_load",
        "ba_weather": "ba_weather",
        "wind_cf": "ba_wind_cf",
        "solar_cf": "ba_solar_cf",
        "scenario_metrics": "ba_scenario_metrics",
    }[product]
    suffix = {
        "load": "load",
        "ba_weather": "weather",
        "wind_cf": "wind_cf",
        "solar_cf": "solar_cf",
        "scenario_metrics": "scenario_metrics",
    }[product]
    return (
        config.package_data_root
        / product_dir
        / f"{ba}_{config.source_bundle}_{config.period_label}_{suffix}.csv"
    )


def dataset_manifest_path(config: PackageConfig) -> Path:
    return config.manifest_root / f"dataset_manifest_{config.source_bundle}_{config.period_label}.csv"


def source_file_manifest_path(config: PackageConfig) -> Path:
    return config.manifest_root / f"source_file_manifest_{config.source_bundle}_{config.period_label}.csv"


def checksums_manifest_path(config: PackageConfig) -> Path:
    return config.manifest_root / f"checksums_sha256_{config.source_bundle}_{config.period_label}.csv"


def package_validation_report_path(config: PackageConfig) -> Path:
    return config.manifest_root / f"package_validation_report_{config.source_bundle}_{config.period_label}.csv"


def generator_capacity_manifest_path(config: PackageConfig) -> Path:
    return (
        config.manifest_root
        / f"{config.generator_set}_capacity_manifest_{config.source_bundle}_{config.period_label}.csv"
    )


def scenario_metric_metadata_manifest_path(config: PackageConfig) -> Path:
    return (
        config.manifest_root
        / f"ba_scenario_metric_metadata_manifest_{config.source_bundle}_{config.period_label}.csv"
    )


def scenario_metric_metadata_manifest_validation_path(config: PackageConfig) -> Path:
    return (
        config.manifest_root
        / f"ba_scenario_metric_metadata_manifest_validation_{config.source_bundle}_{config.period_label}.csv"
    )


def pooled_region_capacity_manifest_path(config: PackageConfig) -> Path:
    return (
        config.manifest_root
        / f"pooled_region_capacity_manifest_{config.source_bundle}_{config.period_label}.csv"
    )


def pooled_region_scenario_metric_metadata_manifest_path(config: PackageConfig) -> Path:
    return (
        config.manifest_root
        / f"pooled_region_scenario_metric_metadata_manifest_{config.source_bundle}_{config.period_label}.csv"
    )


def capacity_manifest_rows(
    config: PackageConfig,
    bas: list[str],
    scenario_metric_metadata_records: list[dict[str, object]] | None = None,
) -> list[dict[str, object]]:
    if scenario_metric_metadata_records is None:
        scenario_metric_metadata_records = scenario_metric_metadata_rows(config, bas)
    scenario_metric_metadata = pd.DataFrame(scenario_metric_metadata_records, columns=SCENARIO_METRIC_METADATA_COLUMNS)
    load_rows = scenario_metric_metadata[scenario_metric_metadata["metric"].astype(str).eq("load_mw")].copy()
    bas_with_load = set(load_rows["ba_code"].astype(str))
    average_load_by_ba = {
        str(row.ba_code): float(row.average_load_mw)
        for row in load_rows.itertuples(index=False)
    }

    rows = []
    for ba in bas:
        wind_capacity = installed_capacity_mw(config, ba, "wind")
        solar_capacity = installed_capacity_mw(config, ba, "solar")
        has_load = ba in bas_with_load
        has_wind = wind_capacity > 0.0
        has_solar = solar_capacity > 0.0
        full_name, interconnection = ba_manifest_metadata(ba)
        rows.append(
            {
                "BA": ba,
                "Peak Load (MW)": peak_load_mw(config, ba),
                "Installed Wind (MW)": wind_capacity,
                "Installed Solar (MW)": solar_capacity,
                "ba_type": ba_type_label(has_load, has_wind, has_solar),
                "has_load": has_load,
                "has_wind": has_wind,
                "has_solar": has_solar,
                "has_renewable": has_wind or has_solar,
                "average_load_mw": round(average_load_by_ba.get(ba, 0.0), 6),
                "total_capacity_mw": round(wind_capacity + solar_capacity, 6),
                "full_name": full_name,
                "interconnection": interconnection,
            }
        )
    return rows


def ba_manifest_metadata(ba: str) -> tuple[str, str]:
    if ba not in BA_MANIFEST_METADATA:
        raise KeyError(f"Missing BA manifest metadata for {ba}")
    return BA_MANIFEST_METADATA[ba]


def ba_type_label(has_load: bool, has_wind: bool, has_solar: bool) -> str:
    if has_load and has_wind and has_solar:
        return "load + wind + solar"
    if has_load and has_wind:
        return "load + wind only"
    if has_load and has_solar:
        return "load + solar only"
    if has_load:
        return "load only"
    if has_wind and has_solar:
        return "wind and solar only"
    if has_wind:
        return "wind only"
    if has_solar:
        return "solar only"
    return "no load or wind or solar"


def validation_capacity_manifest_rows() -> list[dict[str, object]]:
    generator_set = "eia860_2022_operable"
    return [
        {
            "BA": "MISO",
            "Peak Load (MW)": 0.0,
            "Installed Wind (MW)": round(sum_nameplate(Path("inputs") / "regridded_points" / generator_set / "MISO_bchrrr.csv"), 6),
            "Installed Solar (MW)": round(sum_nameplate(Path("inputs") / "regridded_points" / generator_set / "MISO_nsrdb.csv"), 6),
        }
    ]


def scenario_metric_metadata_rows(config: PackageConfig, bas: list[str]) -> list[dict[str, object]]:
    scenario_manifest = read_scenario_manifest(config)
    rows: list[dict[str, object]] = []
    for ba in bas:
        packaged_path = output_path(config, ba, "scenario_metrics")
        source_path = packaged_path if packaged_path.exists() else scenario_metrics_source_path(config, ba)
        if not source_path.exists():
            continue
        frame = pd.read_csv(source_path)
        if not {"time_utc", "scenario"}.issubset(frame.columns):
            continue

        peak_load, average_load = load_scale_from_scenario_frame(config, ba, frame)
        scenario_specs = scenario_specs_for_scenario_metric_metadata(config, ba, frame, scenario_manifest)
        installed_scenario = installed_scenario_name(config.generator_set, ba)
        has_load = "load_mw" in frame.columns and frame["scenario"].astype(str).eq(installed_scenario).any()
        installed_wind_capacity = installed_capacity_mw(config, ba, "wind")
        installed_solar_capacity = installed_capacity_mw(config, ba, "solar")
        ba_metadata = {
            "installed_wind_capacity_mw": installed_wind_capacity,
            "installed_solar_capacity_mw": installed_solar_capacity,
            "installed_total_capacity_mw": installed_wind_capacity + installed_solar_capacity,
            "ba_type": ba_type_label(has_load, installed_wind_capacity > 0.0, installed_solar_capacity > 0.0),
            "has_load": has_load,
            "has_wind": installed_wind_capacity > 0.0,
            "has_solar": installed_solar_capacity > 0.0,
            "has_renewable": installed_wind_capacity > 0.0 or installed_solar_capacity > 0.0,
        }
        if has_load:
            installed_capacity = next(
                (spec for spec in scenario_specs if spec["scenario"] == installed_scenario),
                {
                    "scenario": installed_scenario,
                    "wind_capacity_mw": 0.0,
                    "solar_capacity_mw": 0.0,
                    "total_capacity_mw": 0.0,
                },
            )
            rows.append(
                scenario_metric_metadata_row(
                    config,
                    ba,
                    "load_mw",
                    installed_scenario,
                    packaged_path,
                    installed_capacity,
                    ba_metadata,
                    peak_load,
                    average_load,
                )
            )

        for spec in scenario_specs:
            scenario = str(spec["scenario"])
            scenario_frame = frame.loc[frame["scenario"].astype(str).eq(scenario)]
            if scenario_frame.empty:
                continue
            if "net_load_mw" in frame.columns:
                rows.append(
                    scenario_metric_metadata_row(
                        config,
                        ba,
                        f"net_load_mw__{scenario}",
                        scenario,
                        packaged_path,
                        spec,
                        ba_metadata,
                        peak_load,
                        average_load,
                    )
                )
            if "renew_cf_equiv" in frame.columns and float(spec["total_capacity_mw"]) > 0:
                rows.append(
                    scenario_metric_metadata_row(
                        config,
                        ba,
                        f"renew_cf_equiv__{scenario}",
                        scenario,
                        packaged_path,
                        spec,
                        ba_metadata,
                        peak_load,
                        average_load,
                    )
                )
    return rows


def scenario_metric_metadata_row(
    config: PackageConfig,
    ba: str,
    metric: str,
    scenario: str,
    source_path: Path,
    capacity: dict[str, object],
    ba_metadata: dict[str, object],
    peak_load: float,
    average_load: float,
) -> dict[str, object]:
    return {
        "ba_code": ba,
        "metric": metric,
        "scenario": scenario,
        "source_path": package_relative_path(config, source_path),
        "wind_capacity_mw": round(float(capacity["wind_capacity_mw"]), 6),
        "solar_capacity_mw": round(float(capacity["solar_capacity_mw"]), 6),
        "total_capacity_mw": round(float(capacity["total_capacity_mw"]), 6),
        "installed_wind_capacity_mw": round(float(ba_metadata["installed_wind_capacity_mw"]), 6),
        "installed_solar_capacity_mw": round(float(ba_metadata["installed_solar_capacity_mw"]), 6),
        "installed_total_capacity_mw": round(float(ba_metadata["installed_total_capacity_mw"]), 6),
        "ba_type": ba_metadata["ba_type"],
        "has_load": ba_metadata["has_load"],
        "has_wind": ba_metadata["has_wind"],
        "has_solar": ba_metadata["has_solar"],
        "has_renewable": ba_metadata["has_renewable"],
        "peak_load_mw": round(float(peak_load), 6),
        "average_load_mw": round(float(average_load), 6),
    }


def read_scenario_manifest(config: PackageConfig) -> pd.DataFrame:
    path = scenario_metrics_scenario_manifest_path(config)
    if not path.exists():
        return pd.DataFrame()
    frame = pd.read_csv(path)
    if "ba" in frame.columns:
        frame["ba"] = frame["ba"].astype(str).str.upper()
    if "scenario" in frame.columns:
        frame["scenario"] = frame["scenario"].astype(str)
    return frame


def scenario_specs_for_scenario_metric_metadata(
    config: PackageConfig,
    ba: str,
    frame: pd.DataFrame,
    scenario_manifest: pd.DataFrame,
) -> list[dict[str, object]]:
    specs: list[dict[str, object]] = []
    if not scenario_manifest.empty and {"ba", "scenario"}.issubset(scenario_manifest.columns):
        subset = scenario_manifest.loc[scenario_manifest["ba"].eq(ba)].copy()
        for _, row in subset.iterrows():
            wind = numeric_or_zero(row.get("wind_installed_mw"))
            solar = numeric_or_zero(row.get("solar_installed_mw"))
            total = numeric_or_zero(row.get("total_renew_installed_mw"))
            if total == 0.0:
                total = wind + solar
            specs.append(
                {
                    "scenario": str(row["scenario"]),
                    "wind_capacity_mw": wind,
                    "solar_capacity_mw": solar,
                    "total_capacity_mw": total,
                }
            )
    if specs:
        return specs

    # Fallback for dry local tests when only packaged scenario metrics are staged.
    return [
        {
            "scenario": str(scenario),
            "wind_capacity_mw": 0.0,
            "solar_capacity_mw": 0.0,
            "total_capacity_mw": 0.0,
        }
        for scenario in frame["scenario"].drop_duplicates()
    ]


def load_scale_from_scenario_frame(config: PackageConfig, ba: str, frame: pd.DataFrame) -> tuple[float, float]:
    if "load_mw" not in frame.columns:
        return 0.0, 0.0
    installed_scenario = installed_scenario_name(config.generator_set, ba)
    load = pd.to_numeric(
        frame.loc[frame["scenario"].astype(str).eq(installed_scenario), "load_mw"],
        errors="coerce",
    ).dropna()
    if load.empty:
        load = pd.to_numeric(frame["load_mw"], errors="coerce").dropna()
    if load.empty:
        return 0.0, 0.0
    return float(load.max()), float(load.mean())


def scenario_metric_metadata_validation_rows(
    config: PackageConfig,
    rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    frame = pd.DataFrame(rows, columns=SCENARIO_METRIC_METADATA_COLUMNS)
    out: list[dict[str, object]] = []
    source_paths = [config.output_root / str(path) for path in frame["source_path"].dropna().unique()]
    missing_sources = [path for path in source_paths if not path.exists()]
    out.append(
        scenario_metric_metadata_validation_row(
            "source_files_exist",
            "pass" if not missing_sources else "fail",
            len(missing_sources),
            0,
            ";".join(str(path) for path in missing_sources[:10]),
        )
    )

    missing_scenarios = missing_scenario_metric_metadata_scenarios(config, frame)
    out.append(
        scenario_metric_metadata_validation_row(
            "scenarios_exist",
            "pass" if not missing_scenarios else "fail",
            len(missing_scenarios),
            0,
            ";".join(missing_scenarios[:10]),
        )
    )

    duplicate_count = int(frame.duplicated(["ba_code", "metric"]).sum()) if not frame.empty else 0
    out.append(
        scenario_metric_metadata_validation_row(
            "unique_ba_metric_rows",
            "pass" if duplicate_count == 0 else "fail",
            duplicate_count,
            0,
            "Each BA/scenario metric should appear once.",
        )
    )

    renewable_rows = frame[frame["metric"].astype(str).str.startswith("renew_cf_equiv__")].copy()
    zero_capacity_rows = renewable_rows[
        pd.to_numeric(renewable_rows["total_capacity_mw"], errors="coerce").fillna(0.0) <= 0
    ]
    out.append(
        scenario_metric_metadata_validation_row(
            "renewable_rows_have_capacity",
            "pass" if zero_capacity_rows.empty else "fail",
            len(zero_capacity_rows),
            0,
            ";".join(
                f"{row.ba_code}:{row.metric}" for row in zero_capacity_rows.itertuples(index=False)
            ),
        )
    )

    if frame.empty:
        max_capacity_delta = 0.0
    else:
        wind = pd.to_numeric(frame["wind_capacity_mw"], errors="coerce").fillna(0.0)
        solar = pd.to_numeric(frame["solar_capacity_mw"], errors="coerce").fillna(0.0)
        total = pd.to_numeric(frame["total_capacity_mw"], errors="coerce").fillna(0.0)
        max_capacity_delta = float((total - wind - solar).abs().max())
    out.append(
        scenario_metric_metadata_validation_row(
            "total_capacity_matches_parts",
            "pass" if max_capacity_delta <= SCENARIO_METRIC_METADATA_CAPACITY_TOLERANCE_MW else "fail",
            f"{max_capacity_delta:.6g}",
            f"<={SCENARIO_METRIC_METADATA_CAPACITY_TOLERANCE_MW:.0e}",
            "total_capacity_mw should equal wind_capacity_mw + solar_capacity_mw.",
        )
    )
    return out


def missing_scenario_metric_metadata_scenarios(config: PackageConfig, frame: pd.DataFrame) -> list[str]:
    missing: list[str] = []
    seen: set[str] = set()
    for source_text, group in frame.groupby("source_path"):
        source_path = config.output_root / str(source_text)
        if not source_path.exists():
            continue
        source = pd.read_csv(source_path, usecols=["scenario"])
        scenarios = set(source["scenario"].astype(str))
        for row in group.itertuples(index=False):
            if str(row.scenario) not in scenarios:
                key = f"{row.ba_code}:{row.metric}:{row.scenario}"
                if key not in seen:
                    seen.add(key)
                    missing.append(key)

    scenario_manifest = read_scenario_manifest(config)
    if scenario_manifest.empty or not {"ba", "scenario"}.issubset(scenario_manifest.columns):
        return missing

    manifest_bas = set(frame["ba_code"].dropna().astype(str))
    expected = scenario_manifest.loc[scenario_manifest["ba"].isin(manifest_bas), ["ba", "scenario"]]
    expected = expected.drop_duplicates()
    emitted = set(zip(frame["ba_code"].astype(str), frame["scenario"].astype(str), strict=False))
    for row in expected.itertuples(index=False):
        ba = str(row.ba)
        scenario = str(row.scenario)
        if (ba, scenario) not in emitted:
            key = f"{ba}:missing_scenario_metric_metadata_row:{scenario}"
            if key not in seen:
                seen.add(key)
                missing.append(key)

        source_path = output_path(config, ba, "scenario_metrics")
        if not source_path.exists():
            continue
        source = pd.read_csv(source_path, usecols=["scenario"])
        if scenario not in set(source["scenario"].astype(str)):
            key = f"{ba}:missing_source_scenario:{scenario}"
            if key not in seen:
                seen.add(key)
                missing.append(key)
    return missing


def scenario_metric_metadata_validation_row(
    check: str,
    status: str,
    observed: object,
    expected: object,
    details: str,
) -> dict[str, object]:
    return {
        "check": check,
        "status": status,
        "observed": observed,
        "expected": expected,
        "details": details,
    }


def pooled_region_capacity_manifest_rows(config: PackageConfig) -> list[dict[str, object]]:
    path = (
        config.pooled_scenario_metrics_case_dir
        / f"pool_scenarios_{config.source_bundle}_{config.period_label}.csv"
    )
    if not path.exists():
        return []
    frame = pd.read_csv(path)
    required = {
        "ba",
        "scenario",
        "wind_installed_mw",
        "solar_installed_mw",
        "total_renew_installed_mw",
        "wind_share",
        "solar_share",
        "resource_mix",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    rows: list[dict[str, object]] = []
    for row in frame.itertuples(index=False):
        pooled_region = str(row.ba)
        rows.append(
            {
                "pooled_region": pooled_region,
                "source_bundle": config.source_bundle,
                "start_year": config.start_year,
                "end_year": config.end_year,
                "scenario": str(row.scenario),
                "wind_capacity_mw": round(float(row.wind_installed_mw), 6),
                "solar_capacity_mw": round(float(row.solar_installed_mw), 6),
                "total_capacity_mw": round(float(row.total_renew_installed_mw), 6),
                "wind_share": round(float(row.wind_share), 6) if pd.notna(row.wind_share) else "",
                "solar_share": round(float(row.solar_share), 6) if pd.notna(row.solar_share) else "",
                "resource_mix": str(row.resource_mix),
                "source_path": package_relative_path(
                    config,
                    pooled_scenario_metrics_output_path(config, pooled_region),
                ),
            }
        )
    return rows


def pooled_region_scenario_metric_metadata_rows(
    config: PackageConfig,
    capacity_rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    if not capacity_rows:
        return []
    capacity = pd.DataFrame(capacity_rows)
    rows: list[dict[str, object]] = []
    for pooled_region, region_capacity in capacity.groupby("pooled_region"):
        source_path = pooled_scenario_metrics_output_path(config, str(pooled_region))
        if not source_path.exists():
            continue
        frame = pd.read_csv(source_path)
        if not {"time_utc", "scenario"}.issubset(frame.columns):
            continue
        peak_load, average_load = pooled_load_scale(frame)
        installed = region_capacity.iloc[0]
        has_load = "load_mw" in frame.columns
        has_wind = float(installed["wind_capacity_mw"]) > 0.0
        has_solar = float(installed["solar_capacity_mw"]) > 0.0
        ba_metadata = {
            "installed_wind_capacity_mw": float(installed["wind_capacity_mw"]),
            "installed_solar_capacity_mw": float(installed["solar_capacity_mw"]),
            "installed_total_capacity_mw": float(installed["total_capacity_mw"]),
            "ba_type": ba_type_label(has_load, has_wind, has_solar),
            "has_load": has_load,
            "has_wind": has_wind,
            "has_solar": has_solar,
            "has_renewable": has_wind or has_solar,
        }
        first_scenario = str(frame["scenario"].iloc[0])
        first_capacity = pooled_capacity_row(region_capacity.iloc[0])
        if has_load:
            rows.append(
                scenario_metric_metadata_row(
                    config,
                    str(pooled_region),
                    "load_mw",
                    first_scenario,
                    source_path,
                    first_capacity,
                    ba_metadata,
                    peak_load,
                    average_load,
                )
            )
        for _, cap_row in region_capacity.iterrows():
            scenario = str(cap_row["scenario"])
            capacity_spec = pooled_capacity_row(cap_row)
            scenario_frame = frame.loc[frame["scenario"].astype(str).eq(scenario)]
            if scenario_frame.empty:
                continue
            if "net_load_mw" in frame.columns:
                rows.append(
                    scenario_metric_metadata_row(
                        config,
                        str(pooled_region),
                        f"net_load_mw__{scenario}",
                        scenario,
                        source_path,
                        capacity_spec,
                        ba_metadata,
                        peak_load,
                        average_load,
                    )
                )
            if "renew_cf_equiv" in frame.columns and float(capacity_spec["total_capacity_mw"]) > 0:
                rows.append(
                    scenario_metric_metadata_row(
                        config,
                        str(pooled_region),
                        f"renew_cf_equiv__{scenario}",
                        scenario,
                        source_path,
                        capacity_spec,
                        ba_metadata,
                        peak_load,
                        average_load,
                    )
                )
    return rows


def pooled_capacity_row(row: pd.Series) -> dict[str, object]:
    return {
        "scenario": str(row["scenario"]),
        "wind_capacity_mw": float(row["wind_capacity_mw"]),
        "solar_capacity_mw": float(row["solar_capacity_mw"]),
        "total_capacity_mw": float(row["total_capacity_mw"]),
    }


def pooled_load_scale(frame: pd.DataFrame) -> tuple[float, float]:
    if "load_mw" not in frame.columns:
        return 0.0, 0.0
    load = pd.to_numeric(frame["load_mw"], errors="coerce").dropna()
    if load.empty:
        return 0.0, 0.0
    return float(load.max()), float(load.mean())


def package_relative_path(config: PackageConfig, path: Path) -> str:
    try:
        return path.relative_to(config.output_root).as_posix()
    except ValueError:
        return path.as_posix()


def numeric_or_zero(value: object) -> float:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 0.0
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return 0.0
    return float(numeric)


def peak_load_mw(config: PackageConfig, ba: str) -> float:
    if ba == "MISO_SUBREGION_SUM":
        peaks: list[float] = []
        for year in config.years:
            window = source_window_for_year(config, year)
            hourly: pd.Series | None = None
            for subregion in config.miso_subregions:
                path = load_csv_path(config, subregion, year, window)
                if not path.exists():
                    continue
                frame = pd.read_csv(path, usecols=["time_utc", "load_mw"])
                frame["time_utc"] = pd.to_datetime(frame["time_utc"], utc=True)
                series = frame.set_index("time_utc")["load_mw"].astype(float)
                hourly = series if hourly is None else hourly.add(series, fill_value=0.0)
            if hourly is not None and not hourly.empty:
                peaks.append(float(hourly.max()))
        return round(max(peaks), 6) if peaks else 0.0

    values: list[float] = []
    for row in input_paths_for_product(config, ba, "load"):
        path = Path(str(row["source_path"]))
        if not path.exists():
            continue
        frame = pd.read_csv(path, usecols=["load_mw"])
        values.append(float(pd.to_numeric(frame["load_mw"], errors="coerce").max()))
    return round(max(values), 6) if values else 0.0


def installed_capacity_mw(config: PackageConfig, ba: str, kind: str) -> float:
    if ba.startswith("MISO_"):
        return round(miso_subregion_capacity_mw(config, ba, kind), 6)

    paths = capacity_candidate_paths(config, ba, kind)
    for path in paths:
        if path.exists():
            return round(sum_nameplate(path), 6)
    return 0.0


def miso_subregion_capacity_mw(config: PackageConfig, ba: str, kind: str) -> float:
    target_ba_codes = set(config.miso_subregions if ba == "MISO_SUBREGION_SUM" else (ba,))
    for parent_path in capacity_candidate_paths(config, "MISO", kind):
        if not parent_path.exists():
            continue

        source_key = parent_path.stem.removeprefix("MISO_")
        mapping = pd.read_excel(REPO_ROOT / "inputs" / "miso_subregions" / f"{config.generator_set}_miso_subregions.xlsx")
        mapping = mapping[
            mapping["generator_set"].astype(str).eq(config.generator_set)
            & mapping["source_key"].astype(str).eq(source_key)
            & mapping["ba_code"].astype(str).isin(target_ba_codes)
        ].copy()

        parent = pd.read_csv(parent_path)
        gid_column = next(column for column in parent.columns if column.lower().endswith("_gid"))
        nameplate_column = next(column for column in parent.columns if column.lower().endswith("_nameplate"))
        parent["gid"] = pd.to_numeric(parent[gid_column], errors="coerce").astype("Int64")
        mapping["gid"] = pd.to_numeric(mapping["gid"], errors="coerce").astype("Int64")
        parent = parent.merge(mapping[["gid", "ba_code"]], on="gid")
        return float(pd.to_numeric(parent[nameplate_column], errors="coerce").fillna(0.0).sum())

    return 0.0


def capacity_candidate_paths(config: PackageConfig, ba: str, kind: str) -> list[Path]:
    paths = []
    seen = set()
    for window in config.source_windows:
        source = window.wind_source if kind == "wind" else window.solar_source
        source_label = capacity_source_label(source, window, kind)
        path = (
            Path("inputs")
            / "regridded_points"
            / config.generator_set
            / f"{ba}_{source_label}.csv"
        )
        if path not in seen:
            paths.append(path)
            seen.add(path)
    return paths


def capacity_source_label(source: str, window: SourceWindow, kind: str) -> str:
    if source.startswith("sup3rcc"):
        base = source_name_for(source, window).removeprefix("sup3rcc_")
        return f"sup3rcc_{kind}_{base}"
    return safe_slug(source)


def sum_nameplate(path: Path) -> float:
    frame = pd.read_csv(path)
    candidates = [column for column in frame.columns if column.lower().endswith("_nameplate")]
    candidates.extend(column for column in ("nameplate_mw", "nameplate", "capacity_mw", "capacity") if column in frame)
    if not candidates:
        raise ValueError(f"Could not find a nameplate column in {path}")
    return float(pd.to_numeric(frame[candidates[0]], errors="coerce").fillna(0.0).sum())


def source_row(
    config: PackageConfig,
    ba: str,
    product: str,
    year: int | None,
    source_path: Path,
    role: str,
) -> dict[str, object]:
    return {
        "product": product,
        "ba": ba,
        "source_bundle": config.source_bundle,
        "start_year": config.start_year,
        "end_year": config.end_year,
        "renewable_model_case": config.renewable_model_case,
        "wind_cf_dataset": config.wind_cf_dataset,
        "solar_cf_dataset": config.solar_cf_dataset,
        "wind_sam_json": sam_config_manifest_value(config.wind_cf_dataset),
        "solar_sam_json": sam_config_manifest_value(config.solar_cf_dataset),
        "year": year if year is not None else "",
        "source_role": role,
        "source_path": str(source_path),
        "source_exists": source_path.exists(),
    }


def package_source_inputs(config: PackageConfig, bas: list[str], execute: bool) -> dict[str, list[dict[str, object]]]:
    dataset_rows: list[dict[str, object]] = []
    source_rows: list[dict[str, object]] = []
    checksum_rows: list[dict[str, object]] = []

    for source_path, rel_path, role in source_input_files(config, bas):
        output = config.source_input_root / rel_path
        result = copy_source_input(config, source_path, output, role, execute)
        dataset_rows.append(result["dataset"])
        source_rows.extend(result["sources"])
        if result["checksum"] is not None:
            checksum_rows.append(result["checksum"])

    loss_result = package_loss_assumption_table(config, bas, execute)
    dataset_rows.append(loss_result["dataset"])
    source_rows.extend(loss_result["sources"])
    if loss_result["checksum"] is not None:
        checksum_rows.append(loss_result["checksum"])

    source_period_result = package_load_weather_source_period_table(config, execute)
    dataset_rows.append(source_period_result["dataset"])
    source_rows.extend(source_period_result["sources"])
    if source_period_result["checksum"] is not None:
        checksum_rows.append(source_period_result["checksum"])

    provenance = county_provenance_outputs(config, bas, execute)
    dataset_rows.extend(provenance["datasets"])
    source_rows.extend(provenance["sources"])
    checksum_rows.extend(provenance["checksums"])

    return {"datasets": dataset_rows, "sources": source_rows, "checksums": checksum_rows}


def source_input_files(config: PackageConfig, bas: list[str]) -> list[tuple[Path, Path, str]]:
    rows: list[tuple[Path, Path, str]] = []
    rows.extend(
        [
            (
                REPO_ROOT / "inputs" / "eia860" / "raw" / "2024" / "2___Plant_Y2024.xlsx",
                Path("eia860_2024_raw") / "2___Plant_Y2024.xlsx",
                "raw_eia860_2024_plant_workbook",
            ),
            (
                REPO_ROOT / "inputs" / "eia860" / "raw" / "2024" / "3_1_Generator_Y2024.xlsx",
                Path("eia860_2024_raw") / "3_1_Generator_Y2024.xlsx",
                "raw_eia860_2024_generator_workbook",
            ),
        ]
    )

    normal_bas = [ba for ba in bas if ba != "MISO_SUBREGION_SUM" and not ba.startswith("MISO_")]
    for ba in normal_bas:
        path = REPO_ROOT / "inputs" / "eia860" / "filtered" / f"eia_860_2024_{ba}_operable.csv"
        if path.exists():
            rows.append((path, Path("eia860_2024_filtered") / path.name, "filtered_eia860_2024_operable_ba_csv"))

    for ba in normal_bas:
        for window in config.source_windows:
            for kind, source in (("wind", window.wind_source), ("solar", window.solar_source)):
                label = capacity_source_label(source, window, kind)
                path = REPO_ROOT / "inputs" / "regridded_points" / config.generator_set / f"{ba}_{label}.csv"
                if path.exists():
                    rows.append(
                        (
                            path,
                            Path("eia860_2024_regridded_points") / path.name,
                            f"regridded_{config.generator_set}_{label}",
                        )
                    )

    for label in ("bchrrr", "nsrdb"):
        path = REPO_ROOT / "inputs" / "regridded_points" / "eia860_2022_operable" / f"MISO_{label}.csv"
        if path.exists():
            rows.append(
                (
                    path,
                    Path("eia860_2022_regridded_points") / path.name,
                    f"validation_regridded_eia860_2022_operable_{label}",
                )
            )

    rows.append(
        (
            REPO_ROOT / "inputs" / "miso_subregions" / f"{config.generator_set}_miso_subregions.xlsx",
            Path("eia860_2024_regridded_points") / f"{config.generator_set}_miso_subregions.xlsx",
            "miso_subregion_renewable_mapping_workbook",
        )
    )
    rows.extend(
        [
            (
                REPO_ROOT / "inputs" / "county_centroids" / "county_population_centroids_regridded.csv",
                Path("county_weather_provenance") / "county_population_centroids_regridded.csv",
                "county_centroid_regridded_input",
            ),
            (
                REPO_ROOT / "inputs" / "county_mapping" / "ba_service_territory_2019.csv",
                Path("county_weather_provenance") / "ba_service_territory_2019.csv",
                "ba_county_mapping_input",
            ),
            (
                REPO_ROOT / "inputs" / "population" / "county_populations_2000_to_2020.csv",
                Path("county_weather_provenance") / "county_populations_2000_to_2020.csv",
                "county_population_input",
            ),
            (
                REPO_ROOT / "inputs" / "fips" / "state_and_county_fips_codes.csv",
                Path("county_weather_provenance") / "state_and_county_fips_codes.csv",
                "county_fips_lookup_input",
            ),
            (
                REPO_ROOT / "configs" / "national" / "county_weather_2007_2023.yaml",
                Path("county_weather_provenance") / "county_weather_2007_2023.yaml",
                "historical_county_weather_config",
            ),
            (
                REPO_ROOT / "configs" / "sam" / "wind_gen_standard_no_losses_2.json",
                Path("sam_configs") / "wind_gen_standard_no_losses_2.json",
                "wind_sam_no_scalar_loss_config",
            ),
            (
                REPO_ROOT / "configs" / "sam" / "i_pvwattsv8_single_axis_backtracking_no_losses.json",
                Path("sam_configs") / "i_pvwattsv8_single_axis_backtracking_no_losses.json",
                "solar_sam_no_scalar_loss_config",
            ),
            (
                REPO_ROOT / "inputs" / "county_weather_examples" / "arthur_county_block_population_2020.csv",
                Path("county_weather_provenance")
                / "arthur_county_point_selection_example"
                / "arthur_county_block_population_2020.csv",
                "arthur_county_block_population_example",
            ),
            (
                REPO_ROOT / "inputs" / "county_weather_examples" / "arthur_county_tiger_block_points_2020.csv",
                Path("county_weather_provenance")
                / "arthur_county_point_selection_example"
                / "arthur_county_tiger_block_points_2020.csv",
                "arthur_county_tiger_block_points_example",
            ),
            (
                config.local_data_root
                / "county_weather"
                / "wtk"
                / "bchrrr"
                / "v1.0.0"
                / "bchrrr_conus_2023.h5",
                Path("county_weather_validation_h5") / "bchrrr_conus_2023.h5",
                "validation_county_weather_h5_bchrrr_2023",
            ),
            (
                config.local_data_root
                / "county_weather"
                / "nsrdb"
                / "GOES"
                / "aggregated"
                / "v4.0.0"
                / "nsrdb_2023.h5",
                Path("county_weather_validation_h5") / "nsrdb_2023.h5",
                "validation_county_weather_h5_nsrdb_2023",
            ),
        ]
    )
    rows.extend(
        [
            (
                config.local_data_root
                / "ba_cf"
                / "wtk"
                / "bchrrr"
                / "v1.0.0"
                / "eia860_2022_operable"
                / "wind_gen_standard_no_losses_2"
                / "MISO_wind_bchrrr_2022.csv",
                Path("eia860_2022_validation_cf") / "MISO_wind_bchrrr_2022.csv",
                "validation_weighted_wind_cf_eia860_2022_operable_no_scalar_loss",
            ),
            (
                REPO_ROOT / "configs" / "ba" / "miso_2022_validation_solar.yaml",
                Path("eia860_2022_validation_config") / "miso_2022_validation_solar.yaml",
                "validation_solar_cf_recreation_config",
            ),
            (
                config.local_data_root
                / "ba_cf"
                / "nsrdb"
                / "GOES"
                / "aggregated"
                / "v4.0.0"
                / "eia860_2022_operable"
                / "i_pvwattsv8_single_axis_backtracking_no_losses"
                / "MISO_solar_nsrdb_2022.csv",
                Path("eia860_2022_validation_cf") / "MISO_solar_nsrdb_2022.csv",
                "validation_weighted_solar_cf_eia860_2022_operable_no_scalar_loss",
            ),
            (
                config.local_data_root
                / "site_weather"
                / "wtk"
                / "bchrrr"
                / "v1.0.0"
                / "eia860_2022_operable"
                / "MISO_wind_2022.h5",
                Path("eia860_2022_validation_site_weather_h5") / "MISO_wind_bchrrr_2022.h5",
                "validation_site_weather_wind_eia860_2022_operable",
            ),
            (
                config.local_data_root
                / "site_weather"
                / "nsrdb"
                / "GOES"
                / "aggregated"
                / "v4.0.0"
                / "eia860_2022_operable"
                / "MISO_solar_2022.h5",
                Path("eia860_2022_validation_site_weather_h5") / "MISO_solar_nsrdb_2022.h5",
                "validation_site_weather_solar_eia860_2022_operable",
            ),
            (
                config.local_data_root
                / "site_cf"
                / "wtk"
                / "bchrrr"
                / "v1.0.0"
                / "eia860_2022_operable"
                / "wind_gen_standard_no_losses_2"
                / "MISO_wind_bchrrr_2022.h5",
                Path("eia860_2022_validation_site_cf_h5") / "MISO_wind_bchrrr_2022.h5",
                "validation_site_cf_wind_eia860_2022_operable_no_scalar_loss",
            ),
            (
                config.local_data_root
                / "site_cf"
                / "nsrdb"
                / "GOES"
                / "aggregated"
                / "v4.0.0"
                / "eia860_2022_operable"
                / "i_pvwattsv8_single_axis_backtracking_no_losses"
                / "MISO_solar_nsrdb_2022.h5",
                Path("eia860_2022_validation_site_cf_h5") / "MISO_solar_nsrdb_2022.h5",
                "validation_site_cf_solar_eia860_2022_operable_no_scalar_loss",
            ),
        ]
    )
    for path in sorted((REPO_ROOT / "inputs" / "load_actuals").glob("*.csv")):
        rows.append((path, Path("load_actuals") / path.name, "load_actual_reference_csv"))

    actuals_root = config.local_data_root / "actuals" / "eia930"
    for path in sorted(actuals_root.glob("*_cleaned_load_*.csv")):
        match = LOAD_CLEANED_FILE_RE.match(path.name)
        if not match:
            continue
        ba = match.group("ba")
        year = match.group("year")
        if ba in bas:
            rows.append(
                (
                    path,
                    Path(f"load_actuals_cleaned_{year}") / path.name,
                    f"cleaned_eia930_load_actual_{year}",
                )
            )
    for name in ("MISO_wind_2022.csv", "MISO_solar_2022.csv"):
        rows.append(
            (
                actuals_root / name,
                Path("renewable_actuals") / name,
                "eia930_renewable_actual_reference_csv",
            )
        )
    return dedupe_source_inputs(rows)


def dedupe_source_inputs(rows: list[tuple[Path, Path, str]]) -> list[tuple[Path, Path, str]]:
    out: list[tuple[Path, Path, str]] = []
    seen: set[Path] = set()
    for source_path, rel_path, role in rows:
        if rel_path in seen:
            continue
        seen.add(rel_path)
        out.append((source_path, rel_path, role))
    return out


def copy_source_input(
    config: PackageConfig,
    source_path: Path,
    output: Path,
    role: str,
    execute: bool,
) -> dict[str, object]:
    sources = [source_row(config, "", SOURCE_INPUT_PRODUCT, None, source_path, role)]
    if not source_path.exists():
        return skipped_result(config, "", SOURCE_INPUT_PRODUCT, output, "missing source input", sources)
    if not execute:
        return planned_result(config, "", SOURCE_INPUT_PRODUCT, output, sources, method="copy_source_input")
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_path, output)
    row = dataset_row(
        config,
        "",
        SOURCE_INPUT_PRODUCT,
        status="written",
        reason="",
        output_path=output,
        rows="",
        method="copy_source_input",
    )
    return {"dataset": row, "sources": sources, "checksum": checksum_row(config, "", SOURCE_INPUT_PRODUCT, output)}


def package_loss_assumption_table(config: PackageConfig, bas: list[str], execute: bool) -> dict[str, object]:
    output = (
        config.source_input_root
        / "net_load_loss_assumptions"
        / f"net_load_loss_assumptions_{config.start_year}_{config.end_year}.csv"
    )
    sources = [source_row(config, "", SOURCE_INPUT_PRODUCT, None, config.config_path, "net_load_config_loss_assumptions")]
    rows = loss_assumption_rows(config, bas)
    if not execute:
        return planned_result(config, "", SOURCE_INPUT_PRODUCT, output, sources, method="generate_loss_assumption_table")

    write_csv(output, rows)
    row = dataset_row(
        config,
        "",
        SOURCE_INPUT_PRODUCT,
        status="written",
        reason="",
        output_path=output,
        rows=len(rows),
        method="generate_loss_assumption_table",
    )
    return {"dataset": row, "sources": sources, "checksum": checksum_row(config, "", SOURCE_INPUT_PRODUCT, output)}


def loss_assumption_rows(config: PackageConfig, bas: list[str]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for ba in sorted(bas):
        ba_code = str(ba).strip().upper()
        has_override = ba_code in config.ba_losses
        rows.append(
            {
                "ba": ba_code,
                "wind_loss_pct": loss_pct_for(config, ba_code, "wind"),
                "solar_loss_pct": loss_pct_for(config, ba_code, "solar"),
                "notes": "BA-specific override from net-load config"
                if has_override
                else "Global default from net-load config",
            }
        )
    return rows


def package_load_weather_source_period_table(
    config: PackageConfig,
    execute: bool,
) -> dict[str, object]:
    output = config.source_input_root / f"load_weather_source_periods_{config.period_label}.csv"
    sources = [
        source_row(config, "", SOURCE_INPUT_PRODUCT, None, config.config_path, "net_load_config_source_periods"),
    ]
    if is_historical_public_bundle(config):
        sources.append(
            source_row(
                config,
                "",
                SOURCE_INPUT_PRODUCT,
                None,
                LOAD_FORECAST_CONFIG_PATH,
                "load_forecast_config_source_periods_reference",
            )
        )
    rows = load_weather_source_period_rows(config)
    if not execute:
        return planned_result(config, "", SOURCE_INPUT_PRODUCT, output, sources, method="generate_source_period_table")

    write_csv(output, rows)
    row = dataset_row(
        config,
        "",
        SOURCE_INPUT_PRODUCT,
        status="written",
        reason="",
        output_path=output,
        rows=len(rows),
        method="generate_source_period_table",
    )
    return {"dataset": row, "sources": sources, "checksum": checksum_row(config, "", SOURCE_INPUT_PRODUCT, output)}


def load_weather_source_period_rows(config: PackageConfig) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, window in enumerate(config.source_windows, start=1):
        years = [year for year in window.years if config.start_year <= year <= config.end_year]
        if not years:
            continue
        rows.append(
            {
                "source_bundle": config.source_bundle,
                "source_window_index": index,
                "start_year": min(years),
                "end_year": max(years),
                "load_weather_source": window.load_source,
                "wind_source": window.wind_source,
                "solar_source": window.solar_source,
            }
        )
    return rows


def county_provenance_outputs(config: PackageConfig, bas: list[str], execute: bool) -> dict[str, list[dict[str, object]]]:
    source_paths = county_provenance_source_paths()
    source_rows = [
        source_row(config, "", SOURCE_INPUT_PRODUCT, None, path, role)
        for role, path in source_paths.items()
    ]
    outputs = {
        "county_centroid_provenance": config.source_input_root
        / "county_weather_provenance"
        / "county_centroid_provenance.csv",
        "county_centroid_regrid": config.source_input_root
        / "county_weather_provenance"
        / "county_centroid_regrid.csv",
        "ba_county_population_weights": config.source_input_root
        / "county_weather_provenance"
        / "ba_county_population_weights.csv",
    }
    missing = [path for path in source_paths.values() if not path.exists()]
    datasets: list[dict[str, object]] = []
    checksums: list[dict[str, object]] = []
    if missing:
        for output in outputs.values():
            datasets.append(
                dataset_row(
                    config,
                    "",
                    SOURCE_INPUT_PRODUCT,
                    status="skipped",
                    reason=f"missing {len(missing)} county provenance input(s)",
                    output_path=output,
                    method="generate_county_weather_provenance",
                )
            )
        return {"datasets": datasets, "sources": source_rows, "checksums": checksums}

    if not execute:
        for output in outputs.values():
            datasets.append(
                dataset_row(
                    config,
                    "",
                    SOURCE_INPUT_PRODUCT,
                    status="planned",
                    reason="",
                    output_path=output,
                    method="generate_county_weather_provenance",
                )
            )
        return {"datasets": datasets, "sources": source_rows, "checksums": checksums}

    frames = build_county_provenance_frames(config, bas)
    for key, output in outputs.items():
        output.parent.mkdir(parents=True, exist_ok=True)
        frame = frames[key]
        frame.to_csv(output, index=False)
        datasets.append(
            dataset_row(
                config,
                "",
                SOURCE_INPUT_PRODUCT,
                status="written",
                reason="",
                output_path=output,
                rows=len(frame),
                method="generate_county_weather_provenance",
            )
        )
        checksums.append(checksum_row(config, "", SOURCE_INPUT_PRODUCT, output))
    return {"datasets": datasets, "sources": source_rows, "checksums": checksums}


def county_provenance_source_paths() -> dict[str, Path]:
    return {
        "county_centroid_regridded_input": REPO_ROOT
        / "inputs"
        / "county_centroids"
        / "county_population_centroids_regridded.csv",
        "county_population_input": REPO_ROOT / "inputs" / "population" / "county_populations_2000_to_2020.csv",
        "ba_county_mapping_input": REPO_ROOT / "inputs" / "county_mapping" / "ba_service_territory_2019.csv",
    }


def build_county_provenance_frames(config: PackageConfig, bas: list[str]) -> dict[str, pd.DataFrame]:
    paths = county_provenance_source_paths()
    centroids = pd.read_csv(paths["county_centroid_regridded_input"], dtype={"county_FIPS": str})
    populations = pd.read_csv(paths["county_population_input"], dtype={"county_FIPS": str})
    mapping = pd.read_csv(paths["ba_county_mapping_input"], dtype=str)

    populations["county_fips_norm"] = populations["county_FIPS"].map(normalize_fips)
    centroids["county_fips_norm"] = centroids["county_FIPS"].map(normalize_fips)
    pop_lookup = populations.drop_duplicates("county_fips_norm").set_index("county_fips_norm")

    centroid_provenance = centroids.copy()
    centroid_provenance["county_fips"] = centroid_provenance["county_fips_norm"]
    centroid_provenance["population_year"] = 2020
    centroid_provenance["population"] = centroid_provenance["county_fips"].map(pop_lookup["pop_2020"])
    centroid_provenance = centroid_provenance[
        [
            "county_fips",
            "state_name",
            "state_abbreviation",
            "county_name",
            "population_year",
            "population",
            "county_pop_lat",
            "county_pop_lon",
        ]
    ]

    match_rows: list[dict[str, object]] = []
    for _, row in centroids.iterrows():
        for source in HISTORICAL_REGRID_SOURCE_LABELS:
            gid_col = f"{source}_gid"
            lat_col = f"{source}_lat"
            lon_col = f"{source}_lon"
            if gid_col not in centroids.columns:
                continue
            grid_lat = to_float(row.get(lat_col))
            grid_lon = to_float(row.get(lon_col))
            centroid_lat = to_float(row.get("county_pop_lat"))
            centroid_lon = to_float(row.get("county_pop_lon"))
            match_rows.append(
                {
                    "county_fips": normalize_fips(row.get("county_FIPS")),
                    "county_name": row.get("county_name", ""),
                    "state_name": row.get("state_name", ""),
                    "weather_source": source,
                    "county_pop_lat": centroid_lat,
                    "county_pop_lon": centroid_lon,
                    "selected_gid": row.get(gid_col, ""),
                    "grid_lat": grid_lat,
                    "grid_lon": grid_lon,
                    "distance_km": round(haversine_km(centroid_lat, centroid_lon, grid_lat, grid_lon), 6),
                }
            )
    regrid_matches = pd.DataFrame(match_rows)

    mapping["ba_code_norm"] = mapping["BA_Code"].astype(str).str.strip().str.upper()
    mapping["county_fips_norm"] = mapping["County_FIPS"].map(normalize_fips)
    allowed_bas = {ba for ba in bas if ba != "MISO_SUBREGION_SUM"}
    mapping_rows = mapping[mapping["ba_code_norm"].isin(allowed_bas)].copy()
    if "MISO" in allowed_bas and config.miso_subregions:
        miso_counties = mapping[mapping["ba_code_norm"].isin({code.upper() for code in config.miso_subregions})].copy()
        miso_counties["ba_code_norm"] = "MISO"
        mapping_rows = pd.concat([mapping_rows, miso_counties], ignore_index=True)
    mapping_rows = mapping_rows.drop_duplicates(["ba_code_norm", "county_fips_norm"])
    mapping_rows["population_year"] = 2020
    mapping_rows["population"] = mapping_rows["county_fips_norm"].map(pop_lookup["pop_2020"])
    mapping_rows["population_numeric"] = pd.to_numeric(mapping_rows["population"], errors="coerce")
    totals = mapping_rows.groupby("ba_code_norm")["population_numeric"].transform("sum")
    mapping_rows["normalized_ba_weather_weight"] = mapping_rows["population_numeric"] / totals
    ba_weights = mapping_rows.rename(
        columns={
            "ba_code_norm": "ba",
            "county_fips_norm": "county_fips",
            "County_Name": "county_name",
            "State_Name": "state_name",
        }
    )[
        [
            "ba",
            "county_fips",
            "state_name",
            "county_name",
            "population_year",
            "population",
            "normalized_ba_weather_weight",
        ]
    ].sort_values(["ba", "county_fips"])

    return {
        "county_centroid_provenance": centroid_provenance,
        "county_centroid_regrid": regrid_matches,
        "ba_county_population_weights": ba_weights,
    }


def dataset_row(
    config: PackageConfig,
    ba: str,
    product: str,
    *,
    status: str,
    reason: str,
    output_path: Path,
    rows: int | None = None,
    min_time_utc: str | None = None,
    max_time_utc: str | None = None,
    scenarios: int | None = None,
    method: str | None = None,
) -> dict[str, object]:
    return {
        "product": product,
        "ba": ba,
        "status": status,
        "skip_or_failure_reason": reason,
        "source_bundle": config.source_bundle,
        "start_year": config.start_year,
        "end_year": config.end_year,
        "generator_set": config.generator_set,
        "renewable_model_case": config.renewable_model_case,
        "wind_cf_dataset": config.wind_cf_dataset,
        "solar_cf_dataset": config.solar_cf_dataset,
        "wind_sam_json": sam_config_manifest_value(config.wind_cf_dataset),
        "solar_sam_json": sam_config_manifest_value(config.solar_cf_dataset),
        "wind_loss_pct": loss_pct_for(config, ba, "wind") if ba else config.wind_loss_pct,
        "solar_loss_pct": loss_pct_for(config, ba, "solar") if ba else config.solar_loss_pct,
        "rows": rows if rows is not None else "",
        "min_time_utc": min_time_utc or "",
        "max_time_utc": max_time_utc or "",
        "scenario_count": scenarios if scenarios is not None else "",
        "build_method": method or "",
        "output_path": str(output_path),
    }


def sam_config_manifest_value(dataset: str) -> str:
    path = SAM_CONFIG_PATHS.get(str(dataset))
    return path.as_posix() if path else ""


def planned_result(
    config: PackageConfig,
    ba: str,
    product: str,
    output: Path,
    sources: list[dict[str, object]],
    method: str = "concatenate_yearly_csvs",
) -> dict[str, object]:
    missing = sum(not bool(row["source_exists"]) for row in sources)
    status = "planned" if missing == 0 else "planned_with_missing_sources"
    reason = "" if missing == 0 else f"missing {missing} source file(s)"
    return {
        "dataset": dataset_row(
            config,
            ba,
            product,
            status=status,
            reason=reason,
            output_path=output,
            method=method,
        ),
        "sources": sources,
        "checksum": None,
    }


def skipped_result(
    config: PackageConfig,
    ba: str,
    product: str,
    output: Path,
    reason: str,
    sources: list[dict[str, object]],
) -> dict[str, object]:
    return {
        "dataset": dataset_row(config, ba, product, status="skipped", reason=reason, output_path=output),
        "sources": sources,
        "checksum": None,
    }


def written_result(
    config: PackageConfig,
    ba: str,
    product: str,
    output: Path,
    frame: pd.DataFrame,
    sources: list[dict[str, object]],
    method: str,
) -> dict[str, object]:
    times = pd.to_datetime(frame["time_utc"], utc=True)
    scenarios = int(frame["scenario"].nunique()) if "scenario" in frame.columns else None
    return {
        "dataset": dataset_row(
            config,
            ba,
            product,
            status="written",
            reason="",
            output_path=output,
            rows=len(frame),
            min_time_utc=times.min().strftime("%Y-%m-%dT%H:%M:%SZ"),
            max_time_utc=times.max().strftime("%Y-%m-%dT%H:%M:%SZ"),
            scenarios=scenarios,
            method=method,
        ),
        "sources": sources,
        "checksum": checksum_row(config, ba, product, output),
    }


def checksum_row(config: PackageConfig, ba: str, product: str, output: Path) -> dict[str, object]:
    return {
        "product": product,
        "ba": ba,
        "source_bundle": config.source_bundle,
        "start_year": config.start_year,
        "end_year": config.end_year,
        "file_name": output.name,
        "file_path": str(output),
        "file_size_bytes": output.stat().st_size,
        "sha256": sha256(output),
    }


def print_summary(
    config: PackageConfig,
    dataset_rows: list[dict[str, object]],
    source_rows: list[dict[str, object]],
    *,
    execute: bool,
) -> None:
    status_counts = pd.Series([row["status"] for row in dataset_rows]).value_counts().to_dict()
    missing_sources = sum(not bool(row["source_exists"]) for row in source_rows)
    mode = "execute" if execute else "dry run"
    print(f"Paper dataset package {mode}")
    print(f"  Config: {config.config_path}")
    print(f"  Local data root: {config.local_data_root}")
    print(f"  Output root: {config.output_root}")
    print(f"  Period: {config.start_year}-{config.end_year}")
    print(f"  Source bundle: {config.source_bundle}")
    print(f"  Renewable model case: {config.renewable_model_case}")
    print(f"  Product rows: {len(dataset_rows)}")
    print(f"  Status counts: {status_counts}")
    print(f"  Source files checked: {len(source_rows)}")
    print(f"  Missing source files: {missing_sources}")


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    pd.DataFrame(rows).to_csv(path, index=False)


def package_validation_rows(config: PackageConfig, dataset_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    historical_public = is_historical_public_bundle(config)
    rows.append(
        {
            "check": "bundle_period",
            "product": "",
            "ba": "",
            "status": "pass",
            "observed": f"{config.start_year}-{config.end_year}",
            "expected": f"{config.start_year}-{config.end_year}",
            "details": (
                "Historical public archive period."
                if historical_public
                else "Non-historical/local bundle period; historical-only public archive check is not applied."
            ),
        }
    )
    periods_match, observed_periods, expected_periods = load_weather_source_periods_match_load_config(config)
    rows.append(
        {
            "check": "load_weather_source_periods_match_load_forecast_config",
            "product": SOURCE_INPUT_PRODUCT,
            "ba": "",
            "status": "pass" if periods_match else "fail",
            "observed": observed_periods,
            "expected": expected_periods,
            "details": "Scenario-metrics package source periods should match load-forecast source periods.",
        }
    )
    for dataset in dataset_rows:
        if dataset.get("status") != "written":
            continue
        product = str(dataset.get("product", ""))
        output = Path(str(dataset.get("output_path", "")))
        if product in PRODUCTS or product == POOLED_SCENARIO_METRICS_PRODUCT:
            rows.extend(validate_timeseries_output(config, dataset, output))
        elif product == SOURCE_INPUT_PRODUCT:
            rows.append(
                {
                    "check": "source_input_file_exists",
                    "product": product,
                    "ba": dataset.get("ba", ""),
                    "status": "pass" if output.exists() else "fail",
                    "observed": output.stat().st_size if output.exists() else "",
                    "expected": "file exists",
                    "details": str(output),
                }
            )
    return rows


def is_historical_public_bundle(config: PackageConfig) -> bool:
    return (
        config.source_bundle == "wtk_bchrrr_nsrdb"
        and config.start_year == 2007
        and config.end_year == 2023
    )


def validate_timeseries_output(
    config: PackageConfig,
    dataset: dict[str, object],
    output: Path,
) -> list[dict[str, object]]:
    product = str(dataset["product"])
    ba = str(dataset.get("ba", ""))
    rows: list[dict[str, object]] = []
    if not output.exists():
        return [
            {
                "check": "timeseries_file_exists",
                "product": product,
                "ba": ba,
                "status": "fail",
                "observed": "missing",
                "expected": "file exists",
                "details": str(output),
            }
        ]

    frame = pd.read_csv(output)
    time = pd.to_datetime(frame["time_utc"], errors="coerce", utc=True)
    if product == "ba_weather":
        missing_columns = [column for column in BA_WEATHER_REQUIRED_COLUMNS if column not in frame.columns]
        shorthand_columns = [
            column for column in BA_WEATHER_DISALLOWED_SHORTHAND_COLUMNS if column in frame.columns
        ]
        rows.append(
            {
                "check": "ba_weather_native_schema",
                "product": product,
                "ba": ba,
                "status": "pass" if not missing_columns and not shorthand_columns else "fail",
                "observed": ",".join(frame.columns),
                "expected": ",".join(BA_WEATHER_REQUIRED_COLUMNS),
                "details": (
                    f"missing={','.join(missing_columns) or 'none'}; "
                    f"disallowed_shorthand_columns={','.join(shorthand_columns) or 'none'}"
                ),
            }
        )
    expected_hours, coverage_details = expected_hour_counts(config, product, frame)
    unique_hours = int(time.nunique(dropna=True))
    rows.append(
        {
            "check": "hourly_coverage",
            "product": product,
            "ba": ba,
            "status": "pass" if unique_hours in expected_hours else "fail",
            "observed": unique_hours,
            "expected": "|".join(str(value) for value in expected_hours),
            "details": coverage_details,
        }
    )
    rows.append(
        {
            "check": "duplicate_time_keys",
            "product": product,
            "ba": ba,
            "status": "pass" if duplicate_time_keys(frame, product) == 0 else "fail",
            "observed": duplicate_time_keys(frame, product),
            "expected": 0,
            "details": "BA and pooled scenario metrics are checked by time_utc+scenario; other products by time_utc.",
        }
    )
    numeric = frame.select_dtypes(include="number")
    rows.append(
        {
            "check": "missing_values",
            "product": product,
            "ba": ba,
            "status": "pass" if missing_value_count(frame) == allowed_missing_value_count(frame, product) else "warn",
            "observed": missing_value_count(frame),
            "expected": allowed_missing_value_count(frame, product),
            "details": missing_value_details(product),
        }
    )
    rows.append(
        {
            "check": "numeric_min_max",
            "product": product,
            "ba": ba,
            "status": "pass",
            "observed": numeric_min_max(numeric),
            "expected": "documented physical units",
            "details": "Summary range for manual sanity inspection.",
        }
    )
    if product in {"scenario_metrics", POOLED_SCENARIO_METRICS_PRODUCT}:
        scenario_count = int(frame["scenario"].nunique()) if "scenario" in frame.columns else 0
        missing_base_columns = [column for column in ("time_utc", "scenario") if column not in frame.columns]
        rows.append(
            {
                "check": "scenario_count",
                "product": product,
                "ba": ba,
                "status": "pass" if scenario_count >= 1 and not missing_base_columns else "fail",
                "observed": scenario_count,
                "expected": ">=1",
                "details": f"missing_base_columns={','.join(missing_base_columns) or 'none'}",
            }
        )
    return rows


def expected_hour_counts(config: PackageConfig, product: str, frame: pd.DataFrame) -> tuple[tuple[int, ...], str]:
    full = full_hour_count(config)
    no_leap = no_leap_hour_count(config)
    no_leap_climate = uses_no_leap_climate_calendar(config)

    if product in {"load", "ba_weather"}:
        if no_leap_climate:
            return (
                no_leap,
            ), "No-leap climate-model calendar across the package period: Feb 29 removed."
        return (full,), "Full UTC hourly calendar across the package period."

    if product in {"scenario_metrics", POOLED_SCENARIO_METRICS_PRODUCT}:
        has_renewable_generation = any(has_nonzero_numeric(frame, column) for column in ("wind_mw", "solar_mw"))
        if has_renewable_generation:
            return (no_leap,), "Renewable scenario metrics follow the CF no-leap calendar: Feb 29 removed, Dec 31 retained."
        if no_leap_climate:
            return (
                no_leap,
            ), "Load-only climate-model scenario metrics follow the no-leap calendar: Feb 29 removed."
        return (full,), "Load-only scenario metrics follow the full load calendar."

    if product in {"wind_cf", "solar_cf"}:
        column = product_column(product)
        if has_nonzero_numeric(frame, column):
            return (no_leap,), "Nonzero CF products follow the no-leap calendar: Feb 29 removed, Dec 31 retained."
        return (
            no_leap,
            full,
        ), "Zero-capacity CF fallbacks may follow either the no-leap CF calendar or the full load calendar."

    return (full,), "Full UTC hourly calendar across the package period."


def uses_no_leap_climate_calendar(config: PackageConfig) -> bool:
    return any(bool(window.climate_model) for window in config.source_windows)


def full_hour_count(config: PackageConfig) -> int:
    start = pd.Timestamp(f"{config.start_year}-01-01T00:00:00Z")
    end = pd.Timestamp(f"{config.end_year + 1}-01-01T00:00:00Z")
    return int((end - start) / pd.Timedelta(hours=1))


def no_leap_hour_count(config: PackageConfig) -> int:
    start = pd.Timestamp(f"{config.start_year}-01-01T00:00:00Z")
    end = pd.Timestamp(f"{config.end_year + 1}-01-01T00:00:00Z")
    time = pd.date_range(start, end - pd.Timedelta(hours=1), freq="h")
    return int((~((time.month == 2) & (time.day == 29))).sum())


def has_nonzero_numeric(frame: pd.DataFrame, column: str) -> bool:
    if column not in frame.columns:
        return False
    values = pd.to_numeric(frame[column], errors="coerce").fillna(0.0)
    return bool((values.abs() > 1e-9).any())


def missing_value_count(frame: pd.DataFrame) -> int:
    return int(frame.isna().sum().sum())


def allowed_missing_value_count(frame: pd.DataFrame, product: str) -> int:
    return 0


def numeric_column_or_zero(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(0.0, index=frame.index)
    return pd.to_numeric(frame[column], errors="coerce").fillna(0.0)


def missing_value_details(product: str) -> str:
    if product in {"scenario_metrics", POOLED_SCENARIO_METRICS_PRODUCT}:
        return "Variable-column scenario metrics should not contain NaN cells."
    return "Any NaN cells in packaged file."


def duplicate_time_keys(frame: pd.DataFrame, product: str) -> int:
    scenario_products = {"scenario_metrics", POOLED_SCENARIO_METRICS_PRODUCT}
    columns = ["time_utc", "scenario"] if product in scenario_products and "scenario" in frame.columns else ["time_utc"]
    return int(frame.duplicated(columns).sum())


def numeric_min_max(frame: pd.DataFrame) -> str:
    if frame.empty:
        return ""
    parts = []
    for column in frame.columns:
        series = pd.to_numeric(frame[column], errors="coerce")
        if series.notna().any():
            parts.append(f"{column}:min={series.min():.6g},max={series.max():.6g}")
    return "; ".join(parts)


def product_column(product: str) -> str:
    return {
        "load": "load_mw",
        "wind_cf": "wind_cf",
        "solar_cf": "solar_cf",
    }[product]


def load_weather_source_periods_match_load_config(config: PackageConfig) -> tuple[bool, str, str]:
    package_rows = comparable_source_period_rows(load_weather_source_period_rows(config))
    if not is_historical_public_bundle(config):
        observed = source_period_text(package_rows)
        return True, observed, "not checked for non-historical bundle"
    load_rows = load_forecast_source_period_rows(
        LOAD_FORECAST_CONFIG_PATH,
        start_year=config.start_year,
        end_year=config.end_year,
        source_bundle=config.source_bundle,
    )
    return package_rows == load_rows, source_period_text(package_rows), source_period_text(load_rows)


def comparable_source_period_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    columns = ["start_year", "end_year", "load_weather_source", "wind_source", "solar_source"]
    return [
        {column: row[column] for column in columns}
        for row in sorted(rows, key=lambda row: (int(row["start_year"]), int(row["end_year"])))
    ]


def load_forecast_source_period_rows(
    path: Path,
    *,
    start_year: int,
    end_year: int,
    source_bundle: str,
) -> list[dict[str, object]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    forecast_cases = raw.get("forecast_cases") if isinstance(raw.get("forecast_cases"), dict) else {}
    rows: list[dict[str, object]] = []
    source_window_index = 0
    for windows in forecast_cases.values():
        if not isinstance(windows, list):
            continue
        for window in windows:
            if not isinstance(window, dict):
                continue
            years = [
                year
                for year in load_forecast_window_years(window)
                if start_year <= year <= end_year
            ]
            if not years:
                continue
            source_window_index += 1
            rows.append(
                {
                    "source_bundle": source_bundle,
                    "source_window_index": source_window_index,
                    "start_year": min(years),
                    "end_year": max(years),
                    "load_weather_source": str(window["load_weather_source"]),
                    "wind_source": str(window["wind_source"]),
                    "solar_source": str(window["solar_source"]),
                }
            )
    return comparable_source_period_rows(rows)


def load_forecast_window_years(window: dict[str, object]) -> list[int]:
    if "year_range" in window:
        start, end = window["year_range"]
        return list(range(int(start), int(end) + 1))
    if "years" in window:
        return [int(year) for year in window["years"]]
    return []


def source_period_text(rows: list[dict[str, object]]) -> str:
    if not rows:
        return "none"
    return "; ".join(
        (
            f"{row['start_year']}-{row['end_year']}:"
            f"load={row['load_weather_source']},wind={row['wind_source']},solar={row['solar_source']}"
        )
        for row in rows
    )


def source_window_for_year(config: PackageConfig, year: int) -> SourceWindow:
    for window in config.source_windows:
        if year in window.years:
            return window
    raise ValueError(f"No source window for {year}")


def source_name_for(source: str, window: SourceWindow) -> str:
    source = str(source).strip()
    if source.startswith("sup3rcc") and window.source_label:
        label = safe_slug(window.source_label)
        return label if label.startswith("sup3rcc_") else f"sup3rcc_{label}"
    return safe_slug(source)


def source_parent(
    source: str,
    year: int,
    window: SourceWindow,
    *,
    source_label: str | None = None,
) -> Path:
    source = str(source).strip()
    if source in HISTORICAL_SOURCE_PARENTS:
        return HISTORICAL_SOURCE_PARENTS[source]
    if source.startswith("sup3rcc"):
        if not window.climate_model:
            raise ValueError(f"Sup3rCC source requires climate_model for {year}")
        return Path("sup3rcc") / window.climate_model
    return Path("mixed") / safe_slug(source_label or source)


def derive_source_bundle(windows: tuple[SourceWindow, ...]) -> str:
    labels = []
    for window in windows:
        for source in (window.wind_source, window.load_source, window.solar_source):
            label = source_name_for(source, window)
            if label not in labels:
                labels.append(label)
    return "_".join(labels)


def min_year(windows: tuple[SourceWindow, ...]) -> int:
    return min(year for window in windows for year in window.years)


def max_year(windows: tuple[SourceWindow, ...]) -> int:
    return max(year for window in windows for year in window.years)


def safe_slug(value: object) -> str:
    text = str(value).strip()
    cleaned = "".join(char if char.isalnum() or char in "_.-" else "_" for char in text)
    return cleaned.strip("_") or "unknown"


def code_tuple(raw: object) -> tuple[str, ...]:
    if raw in (None, ""):
        return tuple()
    if isinstance(raw, str):
        return tuple(part.strip().upper() for part in raw.split(",") if part.strip())
    if isinstance(raw, list):
        return tuple(str(part).strip().upper() for part in raw if str(part).strip())
    raise ValueError("BA/code selections must be strings or lists.")


def normalize_fips(value: object) -> str:
    if pd.isna(value):
        return ""
    try:
        return str(int(float(str(value).strip()))).zfill(5)
    except Exception:
        return str(value).strip().zfill(5)


def to_float(value: object) -> float:
    try:
        out = float(value)
    except Exception:
        return math.nan
    return out


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    if any(math.isnan(value) for value in (lat1, lon1, lat2, lon2)):
        return math.nan
    radius_km = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    value = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius_km * math.asin(math.sqrt(value))


def loss_label(value: float) -> str:
    return f"{value:g}pct"


def loss_case_label(config: PackageConfig, kind: str) -> str:
    key = "wind_loss_pct" if kind == "wind" else "solar_loss_pct"
    if config.ba_losses:
        values = {float(losses[key]) for losses in config.ba_losses.values()}
        values.add(float(config.wind_loss_pct if kind == "wind" else config.solar_loss_pct))
        if len(values) > 1:
            return "ba_specific"
    return loss_label(config.wind_loss_pct if kind == "wind" else config.solar_loss_pct)


def loss_pct_for(config: PackageConfig, ba: str, kind: str) -> float:
    key = "wind_loss_pct" if kind == "wind" else "solar_loss_pct"
    losses = config.ba_losses.get(str(ba).strip().upper())
    if losses is not None:
        return float(losses[key])
    return float(config.wind_loss_pct if kind == "wind" else config.solar_loss_pct)


def parse_loss_pct(value: object, *, field: str) -> float:
    try:
        loss_pct = float(value or 0.0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric.") from exc
    if not math.isfinite(loss_pct):
        raise ValueError(f"{field} must be finite.")
    if loss_pct < 0 or loss_pct > 100:
        raise ValueError(f"{field} must be between 0 and 100.")
    return loss_pct


def parse_ba_losses(
    raw: object,
    *,
    global_wind_loss: float,
    global_solar_loss: float,
) -> dict[str, dict[str, float]]:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("ba_losses must be a mapping from BA code to loss settings.")

    allowed = {"wind_loss_pct", "solar_loss_pct"}
    parsed: dict[str, dict[str, float]] = {}
    for ba, settings in raw.items():
        code = str(ba).strip().upper()
        if not code:
            raise ValueError("ba_losses contains an empty BA code.")
        if not isinstance(settings, dict):
            raise ValueError(f"ba_losses.{code} must be a mapping.")
        unknown = set(settings) - allowed
        if unknown:
            raise ValueError(f"ba_losses.{code} has unsupported key(s): {', '.join(sorted(unknown))}.")
        parsed[code] = {
            "wind_loss_pct": parse_loss_pct(
                settings.get("wind_loss_pct", global_wind_loss),
                field=f"ba_losses.{code}.wind_loss_pct",
            ),
            "solar_loss_pct": parse_loss_pct(
                settings.get("solar_loss_pct", global_solar_loss),
                field=f"ba_losses.{code}.solar_loss_pct",
            ),
        }
    return parsed


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    sys.exit(main())
