from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd


def load_packager():
    path = Path(__file__).resolve().parents[1] / "scripts" / "package_paper_dataset.py"
    spec = importlib.util.spec_from_file_location("package_paper_dataset", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def load_release_builder():
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_paper_release_archives.py"
    spec = importlib.util.spec_from_file_location("build_paper_release_archives", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def package_config(packager, tmp_path, *, source_bundle="wtk_bchrrr_nsrdb", climate_model=None):
    return packager.PackageConfig(
        config_path=Path("config.yaml"),
        local_data_root=tmp_path / "local",
        output_root=tmp_path / "paper_data",
        source_bundle=source_bundle,
        start_year=2020,
        end_year=2020,
        generator_set="eia860_2024_operable",
        wind_cf_dataset="wind",
        solar_cf_dataset="solar",
        wind_loss_pct=0.0,
        solar_loss_pct=0.0,
        ba_losses={},
        source_windows=(
            packager.SourceWindow(
                years=(2020,),
                load_source="load_weather",
                wind_source="wind",
                solar_source="solar",
                wind_cf_dataset="wind",
                solar_cf_dataset="solar",
                climate_model=climate_model,
            ),
        ),
        include_miso_subregion_sum=False,
        miso_subregions=(),
        ba_exclude=(),
    )


def test_selected_bas_uses_scenario_metrics_manifest_and_config_exclusions(tmp_path):
    packager = load_packager()
    config = packager.PackageConfig(
        config_path=Path("config.yaml"),
        local_data_root=tmp_path,
        output_root=tmp_path / "paper_data",
        source_bundle="wtk_bchrrr_nsrdb",
        start_year=2007,
        end_year=2023,
        generator_set="eia860_2024_operable",
        wind_cf_dataset="wind",
        solar_cf_dataset="solar",
        wind_loss_pct=0.0,
        solar_loss_pct=0.0,
        ba_losses={},
        source_windows=(
            packager.SourceWindow(
                years=tuple(range(2007, 2024)),
                load_source="bchrrr_nsrdb",
                wind_source="bchrrr",
                solar_source="nsrdb",
                wind_cf_dataset="wind",
                solar_cf_dataset="solar",
            ),
        ),
        include_miso_subregion_sum=True,
        miso_subregions=(),
        ba_exclude=(),
    )
    manifest = packager.scenario_metrics_build_manifest_path(config)
    manifest.parent.mkdir(parents=True)
    pd.DataFrame(
        [
            {"ba": "MISO", "status": "ok"},
            {"ba": "NSB", "status": "ok"},
            {"ba": "SWPP", "status": "error"},
            {"ba": "ERCO", "status": "ok"},
        ]
    ).to_csv(manifest, index=False)

    assert packager.selected_bas(config, None) == ["MISO", "NSB", "ERCO"]
    assert (
        packager.scenario_metrics_source_path(config, "MISO_SUBREGION_SUM").name
        == "MISO_SUM_wtk_bchrrr_nsrdb_2007_2023_scenario_metrics.csv"
    )
    assert (
        packager.output_path(config, "MISO_SUBREGION_SUM", "scenario_metrics").name
        == "MISO_SUBREGION_SUM_wtk_bchrrr_nsrdb_2007_2023_scenario_metrics.csv"
    )


def test_package_config_supports_ba_specific_loss_assumption_rows(tmp_path):
    packager = load_packager()
    config_path = tmp_path / "net_load.yaml"
    config_path.write_text(
        "\n".join(
            [
                "local_data_root: C:/wxdata_local/wxdata",
                "source_bundle: wtk_bchrrr_nsrdb",
                "start_year: 2007",
                "end_year: 2023",
                "generator_set: eia860_2024_operable",
                "wind_cf_dataset: wind_gen_standard_no_losses_2",
                "solar_cf_dataset: i_pvwattsv8_single_axis_backtracking_no_losses",
                "wind_loss_pct: 1",
                "solar_loss_pct: 2",
                "source_windows:",
                "  - years: [2007, 2023]",
                "    load_source: bchrrr_nsrdb",
                "    wind_source: bchrrr",
                "    solar_source: nsrdb",
                "    wind_cf_dataset: wind_gen_standard_no_losses_2",
                "    solar_cf_dataset: i_pvwattsv8_single_axis_backtracking_no_losses",
                "ba_losses:",
                "  MISO:",
                "    wind_loss_pct: 3",
                "    solar_loss_pct: 4",
            ]
        ),
        encoding="utf-8",
    )
    args = SimpleNamespace(
        config=str(config_path),
        local_data_root=None,
        output_root=str(tmp_path / "paper_data"),
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    assert config.renewable_model_case.endswith("__wind_loss_ba_specific__solar_loss_ba_specific")
    assert packager.loss_assumption_rows(config, ["MISO", "CISO"]) == [
        {
            "ba": "CISO",
            "wind_loss_pct": 1.0,
            "solar_loss_pct": 2.0,
            "notes": "Global default from net-load config",
        },
        {
            "ba": "MISO",
            "wind_loss_pct": 3.0,
            "solar_loss_pct": 4.0,
            "notes": "BA-specific override from net-load config",
        },
    ]


def test_dataset_manifest_rows_include_sam_json_provenance():
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root="paper_data",
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)
    row = packager.dataset_row(
        config,
        "MISO",
        "scenario_metrics",
        status="written",
        reason="",
        output_path=Path("paper_data/data/wtk_bchrrr_nsrdb_2007_2023/ba_scenario_metrics/MISO.csv"),
    )

    assert row["renewable_model_case"] == "standard_no_losses"
    assert row["wind_cf_dataset"] == "wind_gen_standard_no_losses_2"
    assert row["solar_cf_dataset"] == "i_pvwattsv8_single_axis_backtracking_no_losses"
    assert row["wind_sam_json"] == "configs/sam/wind_gen_standard_no_losses_2.json"
    assert row["solar_sam_json"] == "configs/sam/i_pvwattsv8_single_axis_backtracking_no_losses.json"


def test_pooled_scenario_metrics_duplicate_keys_use_time_and_scenario():
    packager = load_packager()
    valid = pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024", "split_w50_s50"],
        }
    )
    invalid = pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024", "installed_2024"],
        }
    )

    assert packager.duplicate_time_keys(valid, "pooled_scenario_metrics") == 0
    assert packager.duplicate_time_keys(invalid, "pooled_scenario_metrics") == 1


def test_package_validation_calendar_rules_distinguish_historical_and_climate_bundles(tmp_path):
    packager = load_packager()
    historical = package_config(packager, tmp_path, source_bundle="wtk_bchrrr_nsrdb")
    climate = package_config(
        packager,
        tmp_path,
        source_bundle="taiesm1_historical_ssp245_v022",
        climate_model="conus_taiesm1_historical_r1i1p1f1/v0.2.2",
    )
    load_only = pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024"],
            "load_mw": [100.0],
        }
    )

    assert packager.expected_hour_counts(historical, "load", pd.DataFrame())[0] == (
        packager.full_hour_count(historical),
    )
    assert packager.expected_hour_counts(historical, "ba_weather", pd.DataFrame())[0] == (
        packager.full_hour_count(historical),
    )
    assert packager.expected_hour_counts(climate, "load", pd.DataFrame())[0] == (
        packager.no_leap_hour_count(climate),
    )
    assert packager.expected_hour_counts(climate, "ba_weather", pd.DataFrame())[0] == (
        packager.no_leap_hour_count(climate),
    )
    assert packager.expected_hour_counts(climate, "scenario_metrics", load_only)[0] == (
        packager.no_leap_hour_count(climate),
    )


def test_load_weather_source_period_rows_are_generated_from_config():
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root="paper_data",
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    rows = packager.load_weather_source_period_rows(config)

    assert rows == [
        {
            "source_bundle": "wtk_bchrrr_nsrdb",
            "source_window_index": 1,
            "start_year": 2007,
            "end_year": 2014,
            "load_weather_source": "wtk_nsrdb",
            "wind_source": "wtk",
            "solar_source": "nsrdb",
        },
        {
            "source_bundle": "wtk_bchrrr_nsrdb",
            "source_window_index": 2,
            "start_year": 2015,
            "end_year": 2023,
            "load_weather_source": "bchrrr_nsrdb",
            "wind_source": "bchrrr",
            "solar_source": "nsrdb",
        },
    ]


def test_capacity_manifest_uses_miso_subregion_mapping():
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root="paper_data",
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    rows = packager.capacity_manifest_rows(config, ["MISO", "MISO_0027", "MISO_SUBREGION_SUM"])
    by_ba = {row["BA"]: row for row in rows}

    assert "Peak Load (MW)" in by_ba["MISO"]
    assert by_ba["MISO_0027"]["Installed Wind (MW)"] > 0
    assert by_ba["MISO_0027"]["Installed Solar (MW)"] > 0
    assert "ba_type" in by_ba["MISO_0027"]
    assert by_ba["MISO_0027"]["has_wind"] is True
    assert by_ba["MISO_0027"]["has_solar"] is True
    assert by_ba["MISO_0027"]["has_renewable"] is True
    assert by_ba["MISO_0027"]["total_capacity_mw"] == (
        by_ba["MISO_0027"]["Installed Wind (MW)"] + by_ba["MISO_0027"]["Installed Solar (MW)"]
    )
    assert by_ba["MISO_0027"]["full_name"] == "MISO subregion 0027"
    assert by_ba["MISO_0027"]["interconnection"] == "eastern"
    assert by_ba["MISO_SUBREGION_SUM"]["Installed Wind (MW)"] == by_ba["MISO"]["Installed Wind (MW)"]
    assert by_ba["MISO_SUBREGION_SUM"]["Installed Solar (MW)"] == by_ba["MISO"]["Installed Solar (MW)"]


def test_capacity_manifest_includes_resource_only_renewable_region():
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root="paper_data",
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    rows = packager.capacity_manifest_rows(config, ["AVRN"])
    avrn = rows[0]

    assert avrn["BA"] == "AVRN"
    assert avrn["Peak Load (MW)"] == 0.0
    assert avrn["Installed Wind (MW)"] > 0
    assert avrn["Installed Solar (MW)"] > 0
    assert avrn["has_load"] is False
    assert avrn["has_wind"] is True
    assert avrn["has_solar"] is True
    assert avrn["has_renewable"] is True
    assert avrn["ba_type"] == "wind and solar only"
    assert avrn["average_load_mw"] == 0.0
    assert avrn["total_capacity_mw"] == avrn["Installed Wind (MW)"] + avrn["Installed Solar (MW)"]
    assert avrn["full_name"] == "Avangrid Renewables LLC"
    assert avrn["interconnection"] == "western"


def test_scenario_metric_metadata_manifest_rows_and_validation(tmp_path):
    packager = load_packager()
    config = packager.PackageConfig(
        config_path=Path("config.yaml"),
        local_data_root=tmp_path / "local",
        output_root=tmp_path / "paper_data",
        source_bundle="wtk_bchrrr_nsrdb",
        start_year=2020,
        end_year=2020,
        generator_set="eia860_2024_operable",
        wind_cf_dataset="wind",
        solar_cf_dataset="solar",
        wind_loss_pct=0.0,
        solar_loss_pct=0.0,
        ba_losses={},
        source_windows=(
            packager.SourceWindow(
                years=(2020,),
                load_source="bchrrr_nsrdb",
                wind_source="bchrrr",
                solar_source="nsrdb",
                wind_cf_dataset="wind",
                solar_cf_dataset="solar",
            ),
        ),
        include_miso_subregion_sum=False,
        miso_subregions=(),
        ba_exclude=(),
    )
    scenario_manifest = packager.scenario_metrics_scenario_manifest_path(config)
    scenario_manifest.parent.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ba": "TEST",
                "scenario": "installed_2024",
                "wind_installed_mw": 10.0,
                "solar_installed_mw": 20.0,
                "total_renew_installed_mw": 30.0,
            },
            {
                "ba": "TEST",
                "scenario": "split_w50_s50",
                "wind_installed_mw": 15.0,
                "solar_installed_mw": 15.0,
                "total_renew_installed_mw": 30.0,
            },
        ]
    ).to_csv(scenario_manifest, index=False)

    scenario_metrics = packager.output_path(config, "TEST", "scenario_metrics")
    scenario_metrics.parent.mkdir(parents=True)
    pd.DataFrame(
        {
            "time_utc": [
                "2020-01-01T00:00:00Z",
                "2020-01-01T01:00:00Z",
                "2020-01-01T00:00:00Z",
                "2020-01-01T01:00:00Z",
            ],
            "scenario": [
                "installed_2024",
                "installed_2024",
                "split_w50_s50",
                "split_w50_s50",
            ],
            "load_mw": [100.0, 120.0, 100.0, 120.0],
            "net_load_mw": [80.0, 95.0, 85.0, 90.0],
            "renew_cf_equiv": [0.2, 0.3, 0.4, 0.5],
        }
    ).to_csv(scenario_metrics, index=False)

    rows = packager.scenario_metric_metadata_rows(config, ["TEST"])
    frame = pd.DataFrame(rows)

    assert list(frame.columns) == list(packager.SCENARIO_METRIC_METADATA_COLUMNS)
    assert set(frame["metric"]) == {
        "load_mw",
        "net_load_mw__installed_2024",
        "net_load_mw__split_w50_s50",
        "renew_cf_equiv__installed_2024",
        "renew_cf_equiv__split_w50_s50",
    }
    assert set(frame["source_path"]) == {
        "data/wtk_bchrrr_nsrdb_2020_2020/ba_scenario_metrics/TEST_wtk_bchrrr_nsrdb_2020_2020_scenario_metrics.csv"
    }
    load_row = frame.loc[frame["metric"].eq("load_mw")].iloc[0]
    assert load_row["peak_load_mw"] == 120.0
    assert load_row["average_load_mw"] == 110.0
    split_row = frame.loc[frame["metric"].eq("renew_cf_equiv__split_w50_s50")].iloc[0]
    assert split_row["wind_capacity_mw"] == 15.0
    assert split_row["solar_capacity_mw"] == 15.0
    assert split_row["total_capacity_mw"] == 30.0

    validation = pd.DataFrame(packager.scenario_metric_metadata_validation_rows(config, rows))
    assert set(validation["status"]) == {"pass"}

    scenario_table = pd.read_csv(scenario_manifest)
    pd.concat(
        [
            scenario_table,
            pd.DataFrame(
                [
                    {
                        "ba": "TEST",
                        "scenario": "split_missing",
                        "wind_installed_mw": 10.0,
                        "solar_installed_mw": 20.0,
                        "total_renew_installed_mw": 30.0,
                    }
                ]
            ),
        ],
        ignore_index=True,
    ).to_csv(scenario_manifest, index=False)

    validation = pd.DataFrame(packager.scenario_metric_metadata_validation_rows(config, rows))
    scenario_check = validation.loc[validation["check"].eq("scenarios_exist")].iloc[0]
    assert scenario_check["status"] == "fail"
    assert "TEST:missing_scenario_metric_metadata_row:split_missing" in scenario_check["details"]


def test_load_weather_source_period_table_is_manifest_ready(tmp_path):
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root=str(tmp_path / "paper_data"),
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    result = packager.package_load_weather_source_period_table(config, execute=True)
    output = Path(result["dataset"]["output_path"])
    frame = pd.read_csv(output)

    assert output.name == "load_weather_source_periods_2007_2023.csv"
    assert list(frame.columns) == [
        "source_bundle",
        "source_window_index",
        "start_year",
        "end_year",
        "load_weather_source",
        "wind_source",
        "solar_source",
    ]
    assert len(frame) == 2
    assert result["dataset"]["status"] == "written"
    assert result["dataset"]["build_method"] == "generate_source_period_table"
    assert result["checksum"]["file_name"] == output.name
    assert {row["source_role"] for row in result["sources"]} == {
        "net_load_config_source_periods",
        "load_forecast_config_source_periods_reference",
    }


def test_load_weather_source_periods_match_load_forecast_config():
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root="paper_data",
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    passed, observed, expected = packager.load_weather_source_periods_match_load_config(config)

    assert passed
    assert observed == expected
    assert "2007-2014:load=wtk_nsrdb,wind=wtk,solar=nsrdb" in observed
    assert "2015-2023:load=bchrrr_nsrdb,wind=bchrrr,solar=nsrdb" in observed


def test_county_provenance_ba_weights_sum_to_one_for_selected_bas():
    packager = load_packager()
    args = SimpleNamespace(
        config="configs/net_load/all_bas_2007_2023.yaml",
        local_data_root=None,
        output_root="paper_data",
        start_year=None,
        end_year=None,
    )
    config = packager.load_package_config(args)

    frames = packager.build_county_provenance_frames(config, ["MISO", "MISO_0001"])
    sums = (
        frames["ba_county_population_weights"]
        .groupby("ba")["normalized_ba_weather_weight"]
        .sum()
        .round(8)
        .to_dict()
    )

    assert sums == {"MISO": 1.0, "MISO_0001": 1.0}


def test_ba_weather_package_schema_rejects_legacy_columns():
    packager = load_packager()
    native = pd.DataFrame(
        {
            "time_utc": ["2023-01-01T00:00:00Z"],
            "temperature_2m": [10.0],
            "specifichumidity_2m": [0.004],
            "windspeed_10m": [5.0],
            "ghi": [0.0],
            "relativehumidity_2m": [50.0],
            "pressure_0m": [101325.0],
        }
    )
    packager.validate_ba_weather_schema(native, "native")

    legacy = pd.DataFrame(
        {
            "time_utc": ["2023-01-01T00:00:00Z"],
            "temp": [10.0],
            "q": [0.004],
            "wind": [5.0],
            "ghi": [0.0],
        }
    )
    try:
        packager.validate_ba_weather_schema(legacy, "legacy")
    except ValueError as exc:
        assert "disallowed shorthand columns" in str(exc)
    else:
        raise AssertionError("legacy BA weather schema should fail")


def test_release_archive_builder_writes_expected_zip_manifest(tmp_path):
    builder = load_release_builder()
    context = builder.ReleaseContext(Path("configs/net_load/all_bas_2007_2023.yaml").resolve())
    paper_data = tmp_path / "paper_data"
    for name in [
        "README.md",
        "DATA_DICTIONARY.md",
        "SCENARIO_DICTIONARY.md",
        "SOURCES.md",
        "paper_crosswalk.csv",
    ]:
        path = paper_data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")
    for name in builder.required_manifests(context, paper_data):
        path = paper_data / "manifests" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")
    bundle_root = f"data/{context.bundle_label}"
    for rel in [
        "notebooks/README.md",
        f"{bundle_root}/ba_load/sample.csv",
        f"{bundle_root}/ba_weather/sample.csv",
        f"{bundle_root}/ba_wind_cf/sample.csv",
        f"{bundle_root}/ba_solar_cf/sample.csv",
        f"{bundle_root}/ba_scenario_metrics/sample.csv",
        f"{bundle_root}/pooled_scenario_metrics/sample.csv",
        "data/source_inputs/sample.csv",
    ]:
        path = paper_data / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")
    for name in builder.required_manifests(context, paper_data):
        path = paper_data / "manifests" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")

    out = tmp_path / "release"
    assert builder.main(
        [
            "--paper-data-root",
            str(paper_data),
            "--output-dir",
            str(out),
            "--compression",
            "stored",
        ]
    ) == 0

    assert sorted(path.name for path in out.glob("*.zip")) == sorted(builder.bundle_specs(context, paper_data))
    checksums = pd.read_csv(out / "zip_checksums_sha256.csv")
    validation = pd.read_csv(out / "release_validation_report.csv")
    assert len(checksums) == len(builder.bundle_specs(context, paper_data))
    assert set(checksums["smoke_test"]) == {"pass"}
    assert set(validation["status"]) == {"pass"}
