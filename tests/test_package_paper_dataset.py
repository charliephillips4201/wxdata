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


def test_selected_bas_uses_net_load_manifest_and_config_exclusions(tmp_path):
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
    manifest = packager.net_load_build_manifest_path(config)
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
        packager.net_load_source_path(config, "MISO_SUBREGION_SUM").name
        == "MISO_SUM_wtk_bchrrr_nsrdb_2007_2023_net_load_scenarios.csv"
    )
    assert (
        packager.output_path(config, "MISO_SUBREGION_SUM", "net_load").name
        == "MISO_SUBREGION_SUM_wtk_bchrrr_nsrdb_2007_2023_net_load_scenarios.csv"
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
    for name in builder.REQUIRED_MANIFESTS:
        path = paper_data / "manifests" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")
    for rel in [
        "notebooks/README.md",
        "data/ba_load_2007_2023/sample.csv",
        "data/ba_weather_2007_2023/sample.csv",
        "data/ba_wind_cf_2007_2023/sample.csv",
        "data/ba_solar_cf_2007_2023/sample.csv",
        "data/ba_net_load_scenarios_2007_2023/sample.csv",
        "data/source_inputs/sample.csv",
    ]:
        path = paper_data / rel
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

    assert sorted(path.name for path in out.glob("*.zip")) == sorted(builder.BUNDLES)
    checksums = pd.read_csv(out / "zip_checksums_sha256.csv")
    validation = pd.read_csv(out / "release_validation_report.csv")
    assert len(checksums) == len(builder.BUNDLES)
    assert set(checksums["smoke_test"]) == {"pass"}
    assert set(validation["status"]) == {"pass"}
