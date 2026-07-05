from argparse import Namespace
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import pytest

import wxdata.load as load_module
from wxdata.artifacts import (
    county_weather_h5_path,
    load_weather_path,
    load_output_path,
    regridded_points_relative_path,
    regridded_source_slug,
    site_cf_h5_path,
    weather_h5_path,
    weighted_cf_output_path,
)
from wxdata.ba_weather import _county_dataset_candidates, write_load_weather_forcing
from wxdata.batch import (
    clean_load_actuals_for_set,
    cleaned_load_actuals_manifest_path_for_set,
    ConfigSet,
    load_config_set,
    planned_clean_load_actuals_for_set,
    planned_eia_actuals_for_set,
    planned_load_weather_for_set,
    planned_load_forecasts_for_set,
    planned_site_weather_downloads_for_set,
    planned_weighted_cf_for_set,
)
from wxdata.cli import _apply_sam_file_overrides, _publication_options_from_config, main
from wxdata.config import (
    ConfigError,
    SourceWindow,
    load_config,
    load_county_weather_config,
    normalize_config,
    resolve_config_path,
)
from wxdata.county_weather import (
    county_weather_manifest_path,
    download_county_weather_h5,
    load_county_download_variables_for,
    load_county_variables_for,
    load_weather_dataset_sources,
    planned_county_weather_downloads,
)
from wxdata.eia import ACTUAL_SPECS, actual_requests, actuals_output_path, rows_to_hourly_frame
from wxdata.eia860 import (
    RegridSourceSpec,
    build_regridded_table,
    compare_csv_pair,
    compare_regridded_dirs,
    filtered_filename,
    infer_ba_from_filtered_path,
    merge_plant_generator_frames,
    parse_ba_list,
    regridded_filename,
    write_filtered_ba_files,
)
from wxdata.hsds import _should_retry, _time_index_and_selection_for_source, _time_strings, hsds_kwargs
from wxdata.load import (
    _clean_load_history,
    _configured_mlp_candidates,
    _effective_x_variables,
    _metric_value,
    _previous_load_weather_context,
    _read_weather_for_year,
    _rolling_validation_windows,
    _select_mlp_candidate_or_default,
    _split_development_and_test_years,
    _tell_frame,
    _tell_prediction_frame,
    _tell_training_frame,
    clean_load_actuals,
    cleaned_load_actual_output_path,
    forecast_load,
    forecast_selection as forecast_load_selection,
    miso_load_configs,
    miso_renewable_subregion_configs,
    miso_renewable_subregion_config,
    miso_subregion_config,
    miso_subregion_load_components,
    use_miso_load_subregions,
    use_miso_renewable_subregions,
)
from wxdata.load_settings import (
    BA_LOCAL_TIMEZONES,
    BASE_X_VARIABLES,
    ENGINEERED_X_VARIABLES_LEVELS,
    load_local_timezone,
    local_timezone_for_region,
    tell_x_variables,
)
from wxdata.miso import miso_site_map_path, read_miso_site_map
from wxdata.net_load import (
    CapacityResult,
    DEFAULT_CAPACITY_TOLERANCE_MW,
    NetLoadConfig,
    NetLoadSourceWindow,
    _build_miso_subregion_sum_base,
    analysis_period,
    build_net_load_outputs,
    build_scenario_frame,
    installed_scenario_name,
    installed_capacity,
    load_csv_path as net_load_load_csv_path,
    load_net_load_config,
    planned_net_load_builds,
    regridded_capacity_path,
    renewable_model_case,
    source_window_for_year,
    site_cf_h5_path as net_load_site_cf_h5_path,
    weighted_cf_csv_path as net_load_weighted_cf_csv_path,
)
from wxdata.pool import build_pooled_outputs, load_pool_config, planned_pool_builds
from wxdata.publication_verification import (
    PublicationVerificationOptions,
    _load_component_codes,
    _read_wxdata_weighted_cf_mw,
    compute_load_metrics,
    compute_renewable_metrics,
)
from wxdata.rev_cf import _complete_site_cf_h5, write_site_cf_h5
from wxdata.secrets import resolve_api_key
from wxdata.site_weather import (
    RegriddedMapping,
    _complete_weather_h5,
    _read_meta,
    _write_mapping_meta_datasets,
    download_site_weather_h5,
    download_variables_for,
    download_site_weather,
    read_regridded_mapping,
    regridded_mapping_path,
    variables_for,
)
from wxdata.sources import selections_for_year, weather_selections
from wxdata.time import expected_hour_count, is_feb29
from wxdata.resource_registry import SUP3RCC_MODEL_SPECS, resource_path, sup3rcc_model_shortname
from wxdata.weighted_cf import (
    _cf_frame,
    compute_weighted_cf_for_kind,
    compute_weighted_cf_for_selection,
    weighted_cf_frame,
)
from preprocessing.run_eia860_preprocess import build_parser as build_eia860_runner_parser
from preprocessing.run_eia860_preprocess import _regrid_jobs


def _example_target_year(config):
    """Pick a real target year from a config whose target years may change."""

    assert config.target_years
    return max(config.target_years)


def test_source_cases_allow_overlapping_years():
    windows = (
        SourceWindow("historical_reference", tuple(range(2015, 2024)), "bchrrr", "nsrdb", "bchrrr_nsrdb"),
        SourceWindow(
            "sup3rcc_overlap",
            tuple(range(2015, 2024)),
            "sup3rcc",
            "sup3rcc",
            "sup3rcc",
            scenario="ssp585",
            climate_model="conus_mriesm20_ssp585_r1i1p1f1",
        ),
    )
    selections = selections_for_year(windows, 2022)
    assert [selection.forecast_case for selection in selections] == [
        "historical_reference",
        "sup3rcc_overlap",
    ]


def test_time_helpers_make_leap_years_explicit():
    assert expected_hour_count(2020) == 8784
    assert expected_hour_count(2021) == 8760
    assert is_feb29("2020-02-29T12:00:00Z")


def test_config_normalizes_source_windows(tmp_path):
    data = {
        "region_code": "MISO_0035",
        "forecast_cases": {
            "historical_reference": [
                {
                    "year_range": [2015, 2016],
                    "wind_source": "bchrrr",
                    "solar_source": "nsrdb",
                    "load_weather_source": "bchrrr_nsrdb",
                }
            ]
        },
    }
    config = normalize_config(data, base_dir=tmp_path)
    assert config.region_code == "MISO_0035"
    assert config.source_windows[0].years == (2015, 2016)
    assert config.target_years == (2015, 2016)


def test_config_rejects_climate_label_alias(tmp_path):
    data = {
        "region_code": "MISO",
        "forecast_cases": {
            "historical": [
                {
                    "years": [2022],
                    "wind_source": "bchrrr",
                    "solar_source": "nsrdb",
                    "load_weather_source": "bchrrr_nsrdb",
                    "climate_label": "old_name",
                }
            ]
        },
    }

    with pytest.raises(ConfigError, match="climate_label"):
        normalize_config(data, base_dir=tmp_path)


def test_miso_config_uses_external_local_data_root():
    config = load_config("configs/ba/miso_pilot.yaml")
    target_year = 2022
    assert config.region_code == "MISO"
    assert all(selections_for_year(config.source_windows, year) for year in config.target_years)
    assert config.dry_run is True
    assert config.local_data_root == Path("C:/wxdata_local/wxdata")
    assert ("github/p" + "ie") not in str(config.settings).replace("\\", "/").lower()
    assert config.paths["repo_root"].name == "wxdata"
    assert config.paths["inputs_root"] == config.paths["repo_root"] / "inputs"
    assert resolve_config_path(
        config,
        "{inputs_root}/county_centroids/county_population_centroids_regridded.csv",
    ).exists()
    assert resolve_config_path(config, "{inputs_root}/load_actuals").exists()
    assert resolve_config_path(config, "{inputs_root}/load_actuals/MISO_0001_hourly_load.csv").exists()
    assert not resolve_config_path(config, "{inputs_root}/load_actuals/0001_hourly_load.csv").exists()
    assert resolve_config_path(
        config,
        "{inputs_root}/population/county_populations_2000_to_2020.csv",
    ).exists()
    assert resolve_config_path(
        config,
        "configs/sam/wind_gen_standard_no_losses_2.json",
    ).exists()
    assert resolve_config_path(config, "configs/sam/i_pvwattsv8_single_axis_backtracking_no_losses.json").exists()
    selection = selections_for_year(config.source_windows, target_year)[0]
    assert str(weighted_cf_output_path(config, selection, kind="wind")).endswith(
        "ba_cf\\wtk\\bchrrr\\v1.0.0\\eia860_2024_operable\\"
        "wind_gen_standard_no_losses_2\\"
        f"MISO_wind_bchrrr_{target_year}.csv"
    )
    assert str(weighted_cf_output_path(config, selection, kind="solar")).endswith(
        "ba_cf\\nsrdb\\GOES\\aggregated\\v4.0.0\\eia860_2024_operable\\"
        "i_pvwattsv8_single_axis_backtracking_no_losses\\"
        f"MISO_solar_nsrdb_{target_year}.csv"
    )
    renewable_children = miso_renewable_subregion_configs(config)
    assert [child.region_code for child in renewable_children] == [
        "MISO_0001",
        "MISO_0004",
        "MISO_0006",
        "MISO_0027",
        "MISO_0035",
        "MISO_8910",
    ]
    assert str(weighted_cf_output_path(renewable_children[0], selection, kind="wind")).endswith(
        "ba_cf\\wtk\\bchrrr\\v1.0.0\\eia860_2024_operable\\"
        "wind_gen_standard_no_losses_2\\"
        f"MISO_0001_wind_bchrrr_{target_year}.csv"
    )
    load = config.settings["load"]
    assert "split_datetime" not in load
    assert "end_time" not in load
    assert load["load_outlier_same_hour_deviation_fraction"] == 0.4
    assert load["mlp_selection"] == "rolling"
    assert load["model_selection_metric"] == "RMS_NORM"
    assert load["final_test_year_count"] == 1
    assert load["train_holdout_days"] == 30
    assert load["rolling_validation_windows"] == 4
    assert load["rolling_validation_step_days"] == 90
    assert _configured_mlp_candidates(load) == [
        {"mlp_hidden_layer_sizes": 150, "mlp_max_iter": 1500},
        {"mlp_hidden_layer_sizes": 300, "mlp_max_iter": 2000},
        {"mlp_hidden_layer_sizes": 600, "mlp_max_iter": 2500},
        {"mlp_hidden_layer_sizes": 1200, "mlp_max_iter": 3000},
        {"mlp_hidden_layer_sizes": 2000, "mlp_max_iter": 4000},
    ]
    assert _split_development_and_test_years(load["tell_training_years"], load) == (
        [2019, 2020, 2021, 2022],
        [2023],
    )
    assert load["base_x_variables"] == BASE_X_VARIABLES
    assert tell_x_variables(config) == BASE_X_VARIABLES + ENGINEERED_X_VARIABLES_LEVELS["high"]


def test_load_predictor_aliases_fail_loudly(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "target_years": [2022],
            "forecast_cases": {
                "historical": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {"base_x_variables": ["temp", "q", "wind", "ghi", "Population"]},
        },
        base_dir=tmp_path,
    )

    with pytest.raises(ValueError, match="Unsupported legacy predictor"):
        tell_x_variables(config)


def test_tell_predict_mode_uses_saved_model_artifacts(tmp_path, monkeypatch):
    config = normalize_config(
        {
            "region_code": "MISO",
            "local_data_root": str(tmp_path),
            "target_years": [2050],
            "forecast_cases": {
                "taiesm1": [
                    {
                        "years": [2050],
                        "wind_source": "sup3rcc_wind",
                        "solar_source": "sup3rcc_solar",
                        "load_weather_source": "sup3rcc",
                        "climate_model": "conus_taiesm1_ssp245_r1i1p1f1/v0.2.2",
                        "source_label": "taiesm1_ssp245_v022",
                    }
                ]
            },
            "load": {"mode": "tell_predict"},
        },
        base_dir=tmp_path,
    )
    model_dir = config.paths["load_models"] / "MISO" / "MISO"
    model_dir.mkdir(parents=True)
    (model_dir / "MISO_model.joblib").write_text("model", encoding="utf-8")
    xvars = config.paths["tell"] / "MISO" / "MISO" / "training" / "MISO_x_variables.txt"
    xvars.parent.mkdir(parents=True)
    xvars.write_text("temperature_2m\nPopulation\n", encoding="utf-8")
    selection = selections_for_year(config.source_windows, 2050)[0]
    output = load_output_path(config, selection)

    def fake_predict_tell_load(config, selection, trained):
        assert trained["model_dir"] == model_dir
        assert trained["kwargs"]["x_variables"] == ["temperature_2m", "Population"]
        output.parent.mkdir(parents=True)
        pd.DataFrame({"time_utc": ["2050-01-01T00:00:00Z"], "load_mw": [1.0]}).to_csv(
            output,
            index=False,
        )
        return output

    monkeypatch.setattr(load_module, "_predict_tell_load", fake_predict_tell_load)

    assert forecast_load_selection(config, selection) == output


def test_clean_load_history_requires_current_columns(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "target_years": [2022],
            "forecast_cases": {
                "historical": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
        },
        base_dir=tmp_path,
    )

    with pytest.raises(ValueError, match="missing required columns: Load"):
        _clean_load_history(pd.DataFrame({"Time_UTC": ["2022-01-01T00:00:00Z"]}), config)


def test_rolling_mlp_selection_falls_back_for_short_history(tmp_path):
    config = normalize_config(
        {
            "region_code": "NSB",
            "forecast_cases": {
                "historical": [
                    {
                        "years": [2023],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {
                "mlp_candidates": [
                    {"mlp_hidden_layer_sizes": 150, "mlp_max_iter": 1500},
                    {"mlp_hidden_layer_sizes": 300, "mlp_max_iter": 2000},
                ],
                "train_holdout_days": 30,
                "min_train_history_days": 365,
                "rolling_validation_windows": 4,
            },
        },
        base_dir=tmp_path,
    )
    training = pd.DataFrame({"Time_UTC": pd.date_range("2019-01-01", periods=120, freq="h", tz="UTC")})

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("short-history fallback should not run candidate training")

    assert _select_mlp_candidate_or_default(
        train_fn=fail_if_called,
        config=config,
        training=training,
        training_dir=tmp_path / "training",
        model_dir=tmp_path / "models",
        kwargs={},
    ) == {"mlp_hidden_layer_sizes": 150, "mlp_max_iter": 1500}


def test_all_bas_load_config_expands_county_mapping_batch():
    config_set = load_config_set("configs/ba/all_bas_2007_2059_load.yaml")
    configs = {config.region_code: config for config in config_set.configs}

    assert config_set.label == "ALL_BAS_2007_2059"
    assert len(configs) > 50
    assert {"MISO", "MISO_0027", "SWPP"}.issubset(configs)
    assert configs["SWPP"].target_years[0] == 2007
    assert configs["SWPP"].target_years[-1] == 2059
    assert configs["SWPP"].settings["load"]["tell_region"] == "59504"
    assert configs["MISO"].settings["load"]["tell_region"] == "56669"
    assert configs["MISO"].settings["load"]["miso_subregions"] is False
    assert configs["MISO"].settings["load"]["actuals_source"] == "compiled_inputs"
    assert configs["SWPP"].settings["load"]["actuals_source"] == "compiled_inputs"
    assert configs["AEC"].settings["load"]["actuals_source"] == "eia930"
    assert configs["CISO"].settings["load"]["local_timezone"] == "America/Los_Angeles"
    assert configs["NYIS"].settings["load"]["local_timezone"] == "America/New_York"
    assert configs["AZPS"].settings["load"]["local_timezone"] == "America/Phoenix"
    assert configs["HECO"].settings["load"]["local_timezone"] == "Pacific/Honolulu"
    assert configs["MISO_0027"].settings["load"]["tell_region"] == "0027"
    assert configs["MISO_0027"].settings["load"]["local_timezone"] == "America/New_York"
    assert configs["MISO_0027"].settings["load"]["actuals_source"] == "compiled_inputs"
    rows = planned_load_forecasts_for_set(config_set, years={2007})
    assert len(rows) == len(config_set.configs)
    assert sum(row["region_code"] == "MISO_0027" for row in rows) == 1


def test_all_bas_2007_2023_load_config_plans_ba_weather_batch():
    config_set = load_config_set("configs/ba/all_bas_2007_2023_load.yaml")
    configs = {config.region_code: config for config in config_set.configs}
    rows = planned_load_weather_for_set(config_set, years={2023})

    assert config_set.label == "ALL_BAS_2007_2023"
    assert "NSB" in configs
    assert any(row["region_code"] == "NSB" for row in rows)
    assert all("temperature_2m" in row["expected_columns"] for row in rows)


def test_all_bas_load_defaults_exclude_humidity_predictors():
    expected = [
        "temperature_2m",
        "windspeed_10m",
        "ghi",
        "Population",
        "Hour_sin",
        "Hour_cos",
        "DOY_sin",
        "DOY_cos",
        "DOW_sin",
        "DOW_cos",
        "IsHoliday",
        "CoolDegC",
        "HeatDegC",
        "temperature_2m_roll_mean_24h",
        "temperature_2m_roll_mean_72h",
    ]
    humidity_predictors = {
        "specifichumidity_2m",
        "temperature_2m_x_specifichumidity_2m",
    }

    for path in (
        "configs/ba/all_bas_2007_2023_load.yaml",
        "configs/ba/all_bas_2007_2059_load.yaml",
    ):
        config_set = load_config_set(path)
        assert all(tell_x_variables(config) == expected for config in config_set.configs)

    for path in (
        "configs/ba/all_bas_2007_2023_load_with_humidity.yaml",
        "configs/ba/all_bas_2007_2059_load_with_humidity.yaml",
    ):
        config_set = load_config_set(path)
        assert all(
            humidity_predictors.issubset(tell_x_variables(config))
            for config in config_set.configs
        )


def test_net_load_default_config_source_windows_and_paths():
    config = load_net_load_config("configs/net_load/all_bas_2007_2023.yaml")

    assert config.dry_run is True
    assert "MISO_SUBREGION_SUM" not in config.bas
    assert "MISO_8910" in config.bas
    assert "NSB" in config.bas
    assert config.source_bundle == "wtk_bchrrr_nsrdb"
    assert config.start_year == 2007
    assert config.end_year == 2023
    assert config.capacity_tolerance_mw == DEFAULT_CAPACITY_TOLERANCE_MW
    assert analysis_period(config) == "wtk_bchrrr_nsrdb_2007_2023"
    assert renewable_model_case(config) == "standard_no_losses"
    assert source_window_for_year(config, 2014).load_source == "wtk_nsrdb"
    assert source_window_for_year(config, 2023).wind_source == "bchrrr"

    window = source_window_for_year(config, 2023)
    assert str(net_load_weighted_cf_csv_path(config, "MISO", 2023, window, kind="solar")).endswith(
        "ba_cf\\nsrdb\\GOES\\aggregated\\v4.0.0\\eia860_2024_operable\\"
        "i_pvwattsv8_single_axis_backtracking_no_losses\\MISO_solar_nsrdb_2023.csv"
    )
    planned = planned_net_load_builds(config, years={2023})
    assert sum(row["ba"] == "MISO" for row in planned) == 1
    assert str(next(row for row in planned if row["ba"] == "MISO")["output_csv"]).endswith(
        "scenario_metrics\\mixed\\wtk_bchrrr_nsrdb\\eia860_2024_operable\\"
        "standard_no_losses\\"
        "MISO_wtk_bchrrr_nsrdb_2023_2023_scenario_metrics.csv"
    )
    pool_config = load_pool_config("configs/pool/miso_subregion_sum_2007_2023.yaml")
    pool_plan = planned_pool_builds(pool_config)
    assert pool_plan[0]["region_code"] == "MISO_SUBREGION_SUM"
    assert Path(pool_plan[0]["output_csv"]).name == (
        "MISO_SUBREGION_SUM_wtk_bchrrr_nsrdb_2007_2023_scenario_metrics.csv"
    )


def test_standard_pool_configs_include_regional_members():
    config = load_pool_config("configs/pool/standard_pools_2007_2023.yaml")
    pools = {pool.region_code: pool.members for pool in config.pools}

    assert tuple(pools) == ("MISO_SUBREGION_SUM", "MISO_NCA", "MISO_SA", "WECC", "ROE")
    assert pools["MISO_NCA"] == ("MISO_0001", "MISO_0004", "MISO_0006", "MISO_0027", "MISO_0035")
    assert pools["MISO_SA"] == ("MISO_8910",)
    assert pools["WECC"] == (
        "AVA",
        "AZPS",
        "BANC",
        "BPAT",
        "CHPD",
        "CISO",
        "DOPD",
        "EPE",
        "GCPD",
        "IID",
        "IPCO",
        "LDWP",
        "NEVP",
        "NWMT",
        "PACE",
        "PACW",
        "PGE",
        "PNM",
        "PSCO",
        "PSEI",
        "SCL",
        "SRP",
        "TEPC",
        "TIDC",
        "TPWR",
        "WACM",
        "WALC",
        "WAUW",
        "AVRN",
        "GRIS",
        "GWA",
        "WWA",
    )
    assert pools["ROE"] == (
        "AEC",
        "AECI",
        "CPLE",
        "DUK",
        "FMPP",
        "FPC",
        "FPL",
        "GVL",
        "HST",
        "ISNE",
        "JEA",
        "LGEE",
        "NSB",
        "NYIS",
        "PJM",
        "SC",
        "SCEG",
        "SEC",
        "SOCO",
        "SPA",
        "SWPP",
        "TAL",
        "TEC",
        "TVA",
        "CPLW",
        "NBSO",
        "SEPA",
    )

    taiesm = load_pool_config("configs/pool/standard_pools_2000_2099_taiesm1.yaml")
    assert taiesm.source_bundle == "taiesm1_historical_ssp245_v022"
    assert taiesm.period_label == "2000_2099"
    assert taiesm.renewable_model_case == "standard_no_losses"
    assert {row["region_code"] for row in planned_pool_builds(taiesm)} == set(pools)


def test_taiesm1_net_load_uses_bundle_label_for_mixed_sup3rcc_period():
    config = load_net_load_config("configs/net_load/all_tell_bas_2000_2099_taiesm1.yaml")
    planned = planned_net_load_builds(config)
    miso = next(row for row in planned if row["ba"] == "MISO")
    output = Path(miso["output_csv"])

    assert "mixed\\taiesm1_historical_ssp245_v022" in str(output)
    assert "standard_no_losses" in str(output)
    assert len(str(output)) < 260
    assert output.name == "MISO_taiesm1_historical_ssp245_v022_2000_2099_scenario_metrics.csv"
    assert "MISO_SUBREGION_SUM" not in {row["ba"] for row in planned}


def test_taiesm1_net_load_regridded_capacity_paths_do_not_repeat_kind():
    config = load_net_load_config("configs/net_load/all_tell_bas_2000_2099_taiesm1.yaml")
    historical = source_window_for_year(config, 2000)
    future = source_window_for_year(config, 2015)

    assert regridded_capacity_path(config, "MISO", historical, kind="wind").name == (
        "MISO_sup3rcc_wind_taiesm1_historical_v022.csv"
    )
    assert regridded_capacity_path(config, "MISO", historical, kind="solar").name == (
        "MISO_sup3rcc_solar_taiesm1_historical_v022.csv"
    )
    assert regridded_capacity_path(config, "MISO", future, kind="wind").name == (
        "MISO_sup3rcc_wind_taiesm1_ssp245_v022.csv"
    )


def test_build_net_load_outputs_creates_scenario_manifest_parent(tmp_path, monkeypatch):
    window = NetLoadSourceWindow(
        years=(2023,),
        load_source="l",
        wind_source="w",
        solar_source="s",
        wind_cf_dataset="w",
        solar_cf_dataset="s",
    )
    config = NetLoadConfig(
        config_path=tmp_path / "net_load.yaml",
        repo_root=tmp_path,
        inputs_root=tmp_path / "inputs",
        local_data_root=tmp_path / "local",
        output_root=tmp_path / "scenario_metrics",
        source_bundle="x",
        start_year=2023,
        end_year=2023,
        generator_set="g",
        wind_loss_pct=0.0,
        solar_loss_pct=0.0,
        ba_losses={},
        bas=("TEST",),
        years=(2023,),
        source_windows=(window,),
        include_eia860_operable=True,
        split_wind_shares=(0.0, 0.25, 0.5, 0.75, 1.0),
        include_miso_subregion_sum=False,
        miso_subregions=(),
        miso_mapping_workbook=tmp_path / "inputs" / "miso_subregions" / "map.xlsx",
        stop_on_capacity_mismatch=False,
        capacity_tolerance_mw=1e-6,
        dry_run=False,
    )

    def fake_build_period_output(config_arg, ba, selected):
        assert config_arg == config
        assert ba == "TEST"
        assert selected == (2023,)
        return (
            config.output_root / "unused.csv",
            {"ba": ba, "status": "ok"},
            [{"ba": ba, "year": 2023, "scenario": "installed_2023"}],
        )

    monkeypatch.setattr("wxdata.net_load._build_period_output", fake_build_period_output)

    build_net_load_outputs(config, years={2023})

    scenario_manifests = list(
        config.output_root.rglob(
            "scenario_manifest_x_2023_2023.csv"
        )
    )
    assert len(scenario_manifests) == 1
    assert scenario_manifests[0].is_file()


def test_pool_build_sums_member_scenario_metrics(tmp_path):
    source_root = tmp_path / "scenario_metrics"
    source_root.mkdir()
    output_root = tmp_path / "pooled"
    period = "2020_2020"
    source_bundle = "bundle"
    for member, load, wind, solar in (
        ("A", [10.0, 12.0], [1.0, 2.0], [3.0, 4.0]),
        ("B", [20.0, 22.0], [5.0, 6.0], [7.0, 8.0]),
    ):
        pd.DataFrame(
            {
                "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T01:00:00Z"],
                "scenario": ["installed_2024", "installed_2024"],
                "load_mw": load,
                "wind_mw": wind,
                "solar_mw": solar,
                "net_load_mw": [
                    load[0] - wind[0] - solar[0],
                    load[1] - wind[1] - solar[1],
                ],
            }
        ).to_csv(source_root / f"{member}_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        [
            {
                "ba": "A",
                "scenario": "installed_2024",
                "wind_installed_mw": 10.0,
                "solar_installed_mw": 20.0,
                "total_renew_installed_mw": 30.0,
            },
            {
                "ba": "B",
                "scenario": "installed_2024",
                "wind_installed_mw": 30.0,
                "solar_installed_mw": 40.0,
                "total_renew_installed_mw": 70.0,
            },
        ]
    ).to_csv(source_root / f"scenario_manifest_{source_bundle}_{period}.csv", index=False)
    config_path = tmp_path / "pool.yaml"
    config_path.write_text(
        "\n".join(
            [
                f"local_data_root: {tmp_path.as_posix()}",
                f"source_bundle: {source_bundle}",
                "start_year: 2020",
                "end_year: 2020",
                "generator_set: eia860_2024_operable",
                "renewable_model_case: case",
                f"scenario_metrics_root: {source_root.as_posix()}",
                f"output_root: {output_root.as_posix()}",
                "pools:",
                "  - region_code: AB_SUM",
                "    members: [A, B]",
            ]
        ),
        encoding="utf-8",
    )

    config = load_pool_config(config_path)
    manifest = build_pooled_outputs(config)
    output = output_root / "mixed" / source_bundle / "eia860_2024_operable" / "case" / (
        f"AB_SUM_{source_bundle}_{period}_scenario_metrics.csv"
    )
    frame = pd.read_csv(output)

    assert manifest.exists()
    assert set(frame["scenario"]) == {
        "installed_2024",
        "split_w00_s100",
        "split_w25_s75",
        "split_w50_s50",
        "split_w75_s25",
        "split_w100_s00",
    }
    installed = frame[frame["scenario"].eq("installed_2024")]
    assert installed["load_mw"].tolist() == [30.0, 34.0]
    assert installed["wind_mw"].tolist() == [6.0, 8.0]
    assert installed["solar_mw"].tolist() == [10.0, 12.0]
    assert np.allclose(installed["wind_cf"], [0.15, 0.2])
    assert np.allclose(installed["solar_cf"], [1.0 / 6.0, 0.2])

    split_50 = frame[frame["scenario"].eq("split_w50_s50")]
    assert np.allclose(split_50["wind_mw"], [7.5, 10.0])
    assert np.allclose(split_50["solar_mw"], [50.0 / 6.0, 10.0])
    assert np.allclose(split_50["net_load_mw"], [30.0 - 7.5 - 50.0 / 6.0, 14.0])


def test_pool_build_harmonizes_feb29_only_installed_mismatch(tmp_path):
    source_root = tmp_path / "scenario_metrics"
    source_root.mkdir()
    output_root = tmp_path / "pooled"
    period = "2020_2020"
    source_bundle = "bundle"
    pd.DataFrame(
        {
            "time_utc": [
                "2020-02-28T23:00:00Z",
                "2020-02-29T00:00:00Z",
                "2020-03-01T00:00:00Z",
            ],
            "scenario": ["installed_2024", "installed_2024", "installed_2024"],
            "load_mw": [10.0, 999.0, 12.0],
            "wind_mw": [1.0, 999.0, 2.0],
            "solar_mw": [3.0, 999.0, 4.0],
        }
    ).to_csv(source_root / f"A_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        {
            "time_utc": ["2020-02-28T23:00:00Z", "2020-03-01T00:00:00Z"],
            "scenario": ["installed_2024", "installed_2024"],
            "load_mw": [20.0, 22.0],
            "wind_mw": [5.0, 6.0],
            "solar_mw": [7.0, 8.0],
        }
    ).to_csv(source_root / f"B_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        [
            {
                "ba": "A",
                "scenario": "installed_2024",
                "wind_installed_mw": 10.0,
                "solar_installed_mw": 20.0,
                "total_renew_installed_mw": 30.0,
            },
            {
                "ba": "B",
                "scenario": "installed_2024",
                "wind_installed_mw": 30.0,
                "solar_installed_mw": 40.0,
                "total_renew_installed_mw": 70.0,
            },
        ]
    ).to_csv(source_root / f"scenario_manifest_{source_bundle}_{period}.csv", index=False)
    config_path = tmp_path / "pool.yaml"
    config_path.write_text(
        "\n".join(
            [
                f"local_data_root: {tmp_path.as_posix()}",
                f"source_bundle: {source_bundle}",
                "start_year: 2020",
                "end_year: 2020",
                "generator_set: eia860_2024_operable",
                "renewable_model_case: case",
                f"scenario_metrics_root: {source_root.as_posix()}",
                f"output_root: {output_root.as_posix()}",
                "pools:",
                "  - region_code: AB_SUM",
                "    members: [A, B]",
            ]
        ),
        encoding="utf-8",
    )

    build_pooled_outputs(load_pool_config(config_path))
    output = output_root / "mixed" / source_bundle / "eia860_2024_operable" / "case" / (
        f"AB_SUM_{source_bundle}_{period}_scenario_metrics.csv"
    )
    frame = pd.read_csv(output)
    installed = frame[frame["scenario"].eq("installed_2024")]

    assert not frame["time_utc"].str.contains("-02-29").any()
    assert installed["time_utc"].tolist() == ["2020-02-28T23:00:00Z", "2020-03-01T00:00:00Z"]
    assert installed["load_mw"].tolist() == [30.0, 34.0]
    assert installed["wind_mw"].tolist() == [6.0, 8.0]
    assert installed["solar_mw"].tolist() == [10.0, 12.0]


def test_pool_build_rejects_non_feb29_installed_mismatch(tmp_path):
    source_root = tmp_path / "scenario_metrics"
    source_root.mkdir()
    output_root = tmp_path / "pooled"
    period = "2020_2020"
    source_bundle = "bundle"
    pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T01:00:00Z"],
            "scenario": ["installed_2024", "installed_2024"],
            "load_mw": [10.0, 12.0],
            "wind_mw": [1.0, 2.0],
            "solar_mw": [3.0, 4.0],
        }
    ).to_csv(source_root / f"A_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024"],
            "load_mw": [20.0],
            "wind_mw": [5.0],
            "solar_mw": [7.0],
        }
    ).to_csv(source_root / f"B_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        [
            {
                "ba": "A",
                "scenario": "installed_2024",
                "wind_installed_mw": 10.0,
                "solar_installed_mw": 20.0,
                "total_renew_installed_mw": 30.0,
            },
            {
                "ba": "B",
                "scenario": "installed_2024",
                "wind_installed_mw": 30.0,
                "solar_installed_mw": 40.0,
                "total_renew_installed_mw": 70.0,
            },
        ]
    ).to_csv(source_root / f"scenario_manifest_{source_bundle}_{period}.csv", index=False)
    config_path = tmp_path / "pool.yaml"
    config_path.write_text(
        "\n".join(
            [
                f"local_data_root: {tmp_path.as_posix()}",
                f"source_bundle: {source_bundle}",
                "start_year: 2020",
                "end_year: 2020",
                "generator_set: eia860_2024_operable",
                "renewable_model_case: case",
                f"scenario_metrics_root: {source_root.as_posix()}",
                f"output_root: {output_root.as_posix()}",
                "pools:",
                "  - region_code: AB_SUM",
                "    members: [A, B]",
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="Pooled scenario-metric build had 1 error"):
        build_pooled_outputs(load_pool_config(config_path))
    manifest = output_root / "mixed" / source_bundle / "eia860_2024_operable" / "case" / (
        f"pool_build_manifest_{source_bundle}_{period}.csv"
    )
    reason = pd.read_csv(manifest).loc[0, "skip_or_failure_reason"]
    assert "first non-Feb-29 timestamp" in reason


def test_pool_build_handles_load_only_and_renewable_only_members(tmp_path):
    source_root = tmp_path / "scenario_metrics"
    source_root.mkdir()
    output_root = tmp_path / "pooled"
    period = "2020_2020"
    source_bundle = "bundle"

    pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024", "split_w00_s100"],
            "load_mw": [10.0, 10.0],
            "wind_mw": [1.0, 0.0],
            "solar_mw": [2.0, 3.0],
            "net_load_mw": [7.0, 7.0],
        }
    ).to_csv(source_root / f"FULL_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024"],
            "load_mw": [20.0],
        }
    ).to_csv(source_root / f"LOAD_ONLY_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z"],
            "scenario": ["installed_2024", "split_w00_s100"],
            "wind_mw": [4.0, 0.0],
            "solar_mw": [0.0, 5.0],
        }
    ).to_csv(source_root / f"RENEW_ONLY_{source_bundle}_{period}_scenario_metrics.csv", index=False)
    pd.DataFrame(
        [
            {
                "ba": "FULL",
                "scenario": "installed_2024",
                "wind_installed_mw": 10.0,
                "solar_installed_mw": 20.0,
                "total_renew_installed_mw": 30.0,
            },
            {
                "ba": "FULL",
                "scenario": "split_w00_s100",
                "wind_installed_mw": 0.0,
                "solar_installed_mw": 30.0,
                "total_renew_installed_mw": 30.0,
            },
            {
                "ba": "LOAD_ONLY",
                "scenario": "installed_2024",
                "wind_installed_mw": 0.0,
                "solar_installed_mw": 0.0,
                "total_renew_installed_mw": 0.0,
            },
            {
                "ba": "RENEW_ONLY",
                "scenario": "installed_2024",
                "wind_installed_mw": 40.0,
                "solar_installed_mw": 0.0,
                "total_renew_installed_mw": 40.0,
            },
            {
                "ba": "RENEW_ONLY",
                "scenario": "split_w00_s100",
                "wind_installed_mw": 0.0,
                "solar_installed_mw": 40.0,
                "total_renew_installed_mw": 40.0,
            },
        ]
    ).to_csv(source_root / f"scenario_manifest_{source_bundle}_{period}.csv", index=False)
    config_path = tmp_path / "pool.yaml"
    config_path.write_text(
        "\n".join(
            [
                f"local_data_root: {tmp_path.as_posix()}",
                f"source_bundle: {source_bundle}",
                "start_year: 2020",
                "end_year: 2020",
                "generator_set: eia860_2024_operable",
                "renewable_model_case: case",
                f"scenario_metrics_root: {source_root.as_posix()}",
                f"output_root: {output_root.as_posix()}",
                "scenarios:",
                "  split_wind_shares: [0.0]",
                "pools:",
                "  - region_code: MIXED_POOL",
                "    members: [FULL, LOAD_ONLY, RENEW_ONLY]",
            ]
        ),
        encoding="utf-8",
    )

    build_pooled_outputs(load_pool_config(config_path))
    output = output_root / "mixed" / source_bundle / "eia860_2024_operable" / "case" / (
        f"MIXED_POOL_{source_bundle}_{period}_scenario_metrics.csv"
    )
    frame = pd.read_csv(output)

    assert frame["scenario"].tolist() == ["installed_2024", "split_w00_s100"]
    assert frame["load_mw"].tolist() == [30.0, 30.0]
    assert frame["wind_mw"].tolist() == [5.0, 0.0]
    assert frame["solar_mw"].tolist() == [2.0, 7.0]
    assert frame["net_load_mw"].tolist() == [23.0, 23.0]
    assert np.allclose(frame["wind_cf"], [0.1, 0.1])
    assert np.allclose(frame["solar_cf"], [0.1, 0.1])
    assert np.allclose(frame["renew_cf_equiv"], [0.1, 0.1])


def test_net_load_ba_specific_losses_override_global_defaults(tmp_path):
    config_path = tmp_path / "net_load.yaml"
    config_path.write_text(
        "\n".join(
            [
                "dry_run: true",
                f"local_data_root: {tmp_path.as_posix()}/local",
                f"output_root: {tmp_path.as_posix()}/out",
                "source_bundle: bchrrr_nsrdb",
                "years: [2023]",
                "generator_set: eia860_2024_operable",
                "wind_loss_pct: 1",
                "solar_loss_pct: 2",
                "bas:",
                "  include: [MISO, CISO]",
                "source_windows:",
                "  - years: [2023]",
                "    load_source: bchrrr_nsrdb",
                "    wind_source: bchrrr",
                "    solar_source: nsrdb",
                "    wind_cf_dataset: wind_gen_standard_no_losses_2",
                "    solar_cf_dataset: i_pvwattsv8_single_axis_backtracking_no_losses",
                "ba_losses:",
                "  MISO:",
                "    wind_loss_pct: 3",
                "    solar_loss_pct: 4",
                "scenarios:",
                "  include_eia860_operable: true",
                "  split_wind_shares: [0, 1]",
            ]
        ),
        encoding="utf-8",
    )

    config = load_net_load_config(config_path)
    assert config.ba_losses["MISO"] == {"wind_loss_pct": 3.0, "solar_loss_pct": 4.0}
    assert renewable_model_case(config).endswith("__wind_loss_ba_specific__solar_loss_ba_specific")

    rows = {row["ba"]: row for row in planned_net_load_builds(config)}
    assert rows["MISO"]["wind_loss_pct"] == 3.0
    assert rows["MISO"]["solar_loss_pct"] == 4.0
    assert rows["CISO"]["wind_loss_pct"] == 1.0
    assert rows["CISO"]["solar_loss_pct"] == 2.0


def test_net_load_ba_specific_losses_reject_unknown_keys(tmp_path):
    config_path = tmp_path / "net_load.yaml"
    config_path.write_text(
        "\n".join(
            [
                "years: [2023]",
                "source_windows:",
                "  - years: [2023]",
                "    load_source: bchrrr_nsrdb",
                "    wind_source: bchrrr",
                "    solar_source: nsrdb",
                "    wind_cf_dataset: wind_gen_standard_no_losses_2",
                "    solar_cf_dataset: i_pvwattsv8_single_axis_backtracking_no_losses",
                "ba_losses:",
                "  MISO:",
                "    notes: not allowed here",
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="unsupported key"):
        load_net_load_config(config_path)


def test_net_load_scenario_frame_only_splits_when_wind_and_solar_exist():
    base = pd.DataFrame(
        {
            "time_utc": pd.date_range("2023-01-01", periods=2, freq="h", tz="UTC"),
            "load_mw": [100.0, 120.0],
            "wind_cf": [0.5, 0.25],
            "solar_cf": [0.0, 0.75],
        }
    )
    window = NetLoadSourceWindow(
        years=(2023,),
        load_source="bchrrr_nsrdb",
        wind_source="bchrrr",
        solar_source="nsrdb",
        wind_cf_dataset="wind_gen_standard_no_losses_2",
        solar_cf_dataset="i_pvwattsv8_single_axis_backtracking",
    )

    mixed = build_scenario_frame(
        base,
        ba="TEST",
        year=2023,
        window=window,
        wind_installed_mw=10.0,
        solar_installed_mw=30.0,
    )
    assert mixed["scenario"].nunique() == 6
    assert len(mixed) == 12
    assert np.allclose(mixed["net_load_mw"], mixed["load_mw"] - mixed["wind_mw"] - mixed["solar_mw"])
    assert np.allclose(mixed["renew_cf_equiv"], (mixed["wind_mw"] + mixed["solar_mw"]) / 40.0)
    assert "installed_2023" in mixed["scenario"].unique()
    assert list(mixed.columns) == [
        "time_utc",
        "scenario",
        "load_mw",
        "wind_cf",
        "solar_cf",
        "wind_mw",
        "solar_mw",
        "net_load_mw",
        "renew_cf_equiv",
    ]

    solar_only = build_scenario_frame(
        base,
        ba="TEST",
        year=2023,
        window=window,
        wind_installed_mw=0.0,
        solar_installed_mw=30.0,
    )
    assert solar_only["scenario"].drop_duplicates().tolist() == ["installed_2023", "split_w00_s100"]
    assert np.allclose(solar_only["solar_mw"], solar_only["solar_cf"] * 30.0)
    assert "wind_cf" not in solar_only.columns

    load_only = build_scenario_frame(
        base[["time_utc", "load_mw"]],
        ba="TEST",
        year=2023,
        window=window,
        wind_installed_mw=0.0,
        solar_installed_mw=0.0,
    )
    assert list(load_only.columns) == ["time_utc", "scenario", "load_mw"]
    assert load_only["scenario"].drop_duplicates().tolist() == ["installed_2023"]

    resource_only = build_scenario_frame(
        base[["time_utc", "wind_cf", "solar_cf"]],
        ba="TEST",
        year=2023,
        window=window,
        wind_installed_mw=10.0,
        solar_installed_mw=30.0,
    )
    assert "load_mw" not in resource_only.columns
    assert "net_load_mw" not in resource_only.columns
    assert "renew_cf_equiv" in resource_only.columns


def test_net_load_installed_scenario_name_follows_filtered_eia860_convention():
    assert installed_scenario_name("eia860_2024_operable", "MISO") == "installed_2024"
    assert installed_scenario_name("eia860_2022_operable", "MISO_0001") == "installed_2022"


def test_net_load_rejects_old_installed_actual_config_key(tmp_path):
    config_path = tmp_path / "net_load.yaml"
    config_path.write_text(
        "\n".join(
            [
                "years: [2023]",
                "source_windows:",
                "  - years: [2023]",
                "    load_source: bchrrr_nsrdb",
                "    wind_source: bchrrr",
                "    solar_source: nsrdb",
                "    wind_cf_dataset: wind_dataset",
                "    solar_cf_dataset: solar_dataset",
                "scenarios:",
                "  include_installed_actual: true",
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="include_eia860_operable"):
        load_net_load_config(config_path)


def test_net_load_miso_subregion_sum_preserves_no_leap_cf_calendar(tmp_path, monkeypatch):
    window = NetLoadSourceWindow(
        years=(2020,),
        load_source="bchrrr_nsrdb",
        wind_source="bchrrr",
        solar_source="nsrdb",
        wind_cf_dataset="wind_dataset",
        solar_cf_dataset="solar_dataset",
    )
    config = NetLoadConfig(
        config_path=tmp_path / "net_load.yaml",
        repo_root=tmp_path,
        inputs_root=tmp_path / "inputs",
        local_data_root=tmp_path / "local",
        output_root=tmp_path / "out",
        source_bundle="bchrrr_nsrdb",
        start_year=2020,
        end_year=2020,
        generator_set="eia860_2024_operable",
        wind_loss_pct=0.0,
        solar_loss_pct=0.0,
        ba_losses={},
        bas=("MISO_SUBREGION_SUM",),
        years=(2020,),
        source_windows=(window,),
        include_eia860_operable=True,
        split_wind_shares=(0.0, 0.25, 0.5, 0.75, 1.0),
        include_miso_subregion_sum=True,
        miso_subregions=("MISO_0001", "MISO_0004"),
        miso_mapping_workbook=tmp_path / "inputs" / "miso_subregions" / "map.xlsx",
        stop_on_capacity_mismatch=False,
        capacity_tolerance_mw=1e-6,
        dry_run=True,
    )
    full_times = [
        "2020-01-01T00:00:00Z",
        "2020-02-29T00:00:00Z",
        "2020-12-31T23:00:00Z",
    ]
    cf_times = ["2020-01-01T00:00:00Z", "2020-12-31T23:00:00Z"]
    for ba, loads in {"MISO_0001": [100.0, 200.0, 300.0], "MISO_0004": [10.0, 20.0, 30.0]}.items():
        path = net_load_load_csv_path(config, ba, 2020, window)
        path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"time_utc": full_times, "load_mw": loads}).to_csv(path, index=False)

    wind_path = net_load_weighted_cf_csv_path(config, "MISO_0001", 2020, window, kind="wind")
    wind_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"time_utc": cf_times, "wind_cf": [0.5, 0.75]}).to_csv(wind_path, index=False)

    def fake_installed_capacity(config_arg, ba, year, window_arg, *, kind):
        if ba == "MISO_0001" and kind == "wind":
            return CapacityResult(10.0, None, "test")
        return CapacityResult(0.0, None, "test")

    monkeypatch.setattr("wxdata.net_load.installed_capacity", fake_installed_capacity)

    base, wind_capacity, solar_capacity = _build_miso_subregion_sum_base(config, 2020, window)
    times = pd.to_datetime(base["time_utc"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ").tolist()

    assert times == cf_times
    assert list(base["load_mw"]) == [110.0, 330.0]
    assert list(base["wind_cf"]) == [0.5, 0.75]
    assert list(base["solar_cf"]) == [0.0, 0.0]
    assert wind_capacity.capacity_mw == 10.0
    assert solar_capacity.capacity_mw == 0.0


def test_net_load_miso_capacity_uses_workbook_when_h5_has_no_ba_code(tmp_path):
    window = NetLoadSourceWindow(
        years=(2024,),
        load_source="sup3rcc",
        wind_source="sup3rcc",
        solar_source="sup3rcc",
        wind_cf_dataset="wind_dataset",
        solar_cf_dataset="solar_dataset",
        climate_model="conus_mriesm20_ssp585_r1i1p1f1",
        source_label="mriesm20_ssp585",
    )
    config = NetLoadConfig(
        config_path=tmp_path / "net_load.yaml",
        repo_root=tmp_path,
        inputs_root=tmp_path / "inputs",
        local_data_root=tmp_path / "local",
        output_root=tmp_path / "out",
        source_bundle="sup3rcc_mriesm20_ssp585",
        start_year=2024,
        end_year=2024,
        generator_set="eia860_2024_operable",
        wind_loss_pct=0.0,
        solar_loss_pct=0.0,
        ba_losses={},
        bas=("MISO_0001",),
        years=(2024,),
        source_windows=(window,),
        include_eia860_operable=True,
        split_wind_shares=(0.0, 0.25, 0.5, 0.75, 1.0),
        include_miso_subregion_sum=False,
        miso_subregions=("MISO_0001", "MISO_0004"),
        miso_mapping_workbook=tmp_path / "inputs" / "miso_subregions" / "map.xlsx",
        stop_on_capacity_mismatch=True,
        capacity_tolerance_mw=1e-6,
        dry_run=True,
    )
    h5_path = net_load_site_cf_h5_path(config, "MISO", 2024, window, kind="wind")
    h5_path.parent.mkdir(parents=True)
    with h5py.File(h5_path, "w") as h5_file:
        h5_file.create_dataset("gids", data=np.asarray([101, 102, 103], dtype="int64"))
        h5_file.create_dataset("nameplate_mw", data=np.asarray([10.0, 20.0, 30.0]))
        h5_file.create_dataset("time_utc", data=np.asarray([b"2024-01-01T00:00:00Z"]))
        h5_file.create_dataset("wind_dataset", data=np.zeros((1, 3)))

    config.miso_mapping_workbook.parent.mkdir(parents=True)
    pd.DataFrame(
        {
            "generator_set": ["eia860_2024_operable"] * 3,
            "source_key": ["sup3rcc_wind_mriesm20_ssp585"] * 3,
            "gid": ["101", "102", "103"],
            "lat": ["46.0", "46.1", "45.5"],
            "lon": ["-104.0", "-104.1", "-103.5"],
            "miso_lrz": ["LRZ1", "LRZ1", "LRZ4"],
            "ba_code": ["MISO_0001", "MISO_0001", "MISO_0004"],
            "ba_number": ["0001", "0001", "0004"],
            "assignment_method": ["test"] * 3,
            "notes": [""] * 3,
        }
    ).to_excel(config.miso_mapping_workbook, sheet_name="mapping", index=False)

    capacity = installed_capacity(config, "MISO_0001", 2024, window, kind="wind")

    assert capacity.capacity_mw == 30.0
    assert capacity.source == "miso_parent_site_cf_h5"


def test_ba_local_timezone_mapping_covers_county_mapping_batch():
    config_set = load_config_set("configs/ba/all_bas_2007_2059_load.yaml")
    region_codes = {config.region_code for config in config_set.configs}
    missing = sorted(region_codes - set(BA_LOCAL_TIMEZONES))

    assert missing == []
    for timezone in sorted({BA_LOCAL_TIMEZONES[code] for code in region_codes}):
        pd.Timestamp("2022-01-01T00:00:00Z").tz_convert(timezone)


def test_local_timezone_for_region_uses_load_settings_mapping_only():
    assert local_timezone_for_region("CISO") == "America/Los_Angeles"
    with pytest.raises(ValueError, match="No local timezone mapping is configured for BA UNKNOWN"):
        local_timezone_for_region("UNKNOWN")

    config = normalize_config(
        {
            "region_code": "CISO",
            "geography_type": "ba",
            "target_years": [2022],
            "local_data_root": "C:/wxdata_local/wxdata",
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {"mode": "tell", "local_timezone": "America/Denver"},
        },
        base_dir=Path.cwd(),
    )

    assert load_local_timezone(config) == "America/Los_Angeles"


def test_all_bas_actuals_plan_downloads_eia_training_loads_only():
    config_set = load_config_set("configs/ba/all_bas_2007_2059_load.yaml")
    rows = planned_eia_actuals_for_set(config_set)
    regions = {config.region_code for config in config_set.configs}
    compiled_regions = {
        config.region_code
        for config in config_set.configs
        if config.settings["load"].get("actuals_source") == "compiled_inputs"
    }

    assert len(rows) == (len(regions) - len(compiled_regions)) * 5
    assert {row["kind"] for row in rows} == {"load"}
    assert {row["year"] for row in rows} == {2019, 2020, 2021, 2022, 2023}
    assert {row["purpose"] for row in rows} == {"tell_training"}
    assert "MISO_0027" not in {row["region_code"] for row in rows}
    assert "SWPP" not in {row["region_code"] for row in rows}


def test_all_bas_eia930_load_actual_archive_config_plans_target_years():
    config_set = load_config_set("configs/ba/all_bas_2007_2023_eia930_load_actuals.yaml")
    rows = planned_eia_actuals_for_set(config_set)
    boundary_rows = planned_eia_actuals_for_set(config_set, years={2007, 2023})

    assert config_set.label == "ALL_BAS_2007_2023_EIA930_LOAD_ACTUALS"
    assert len(rows) == len(config_set.configs) * 17
    assert {row["kind"] for row in rows} == {"load"}
    assert {row["purpose"] for row in rows} == {"target"}
    assert {row["year"] for row in rows} == set(range(2007, 2024))
    assert len(boundary_rows) == len(config_set.configs) * 2
    assert {row["year"] for row in boundary_rows} == {2007, 2023}


def test_clean_load_actuals_writes_operational_archive(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {"mode": "none"},
        },
        base_dir=tmp_path,
    )
    raw_path = actuals_output_path(config, "load", 2022)
    raw_path.parent.mkdir(parents=True)
    pd.DataFrame(
        {
            "time_utc": [
                "2022-01-01T00:00:00Z",
                "2022-01-01T01:00:00Z",
                "2022-01-01T02:00:00Z",
            ],
            "load_actual_mw": [1000.0, 0.0, 1020.0],
        }
    ).to_csv(raw_path, index=False)

    manifest = clean_load_actuals(config, years={2022})
    out_path = cleaned_load_actual_output_path(config, 2022)
    cleaned = pd.read_csv(out_path)
    manifest_frame = pd.read_csv(manifest)

    assert list(cleaned.columns) == [
        "time_utc",
        "load_actual_mw_raw",
        "load_actual_mw_clean",
        "load_clean_flag",
        "load_flag_missing_nonpositive",
        "load_flag_same_hour_7d_median_outlier",
        "load_clean_reason",
    ]
    assert len(cleaned) == 8760
    flagged = cleaned.loc[cleaned["time_utc"].eq("2022-01-01T01:00:00Z")].iloc[0]
    assert bool(flagged["load_clean_flag"]) is True
    assert flagged["load_clean_reason"] == "missing_or_nonpositive"
    assert manifest_frame.loc[0, "status"] == "ok"
    assert manifest_frame.loc[0, "missing_input_hours"] == 8757


def test_clean_load_actuals_batch_reports_missing_raw_inputs(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "target_years": [2007],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical": [
                    {
                        "years": [2007],
                        "wind_source": "wtk",
                        "solar_source": "nsrdb",
                        "load_weather_source": "wtk_nsrdb",
                    }
                ]
            },
            "load": {"mode": "none"},
        },
        base_dir=tmp_path,
    )
    tiny_set = ConfigSet(label="TINY", configs=(config,), is_batch=True)

    with pytest.raises(RuntimeError, match="Cleaned load actuals batch had"):
        clean_load_actuals_for_set(tiny_set, years={2007})


def test_clean_load_actuals_plan_uses_operational_manifest_name():
    config_set = load_config_set("configs/ba/all_bas_2007_2023_eia930_load_actuals.yaml")
    rows = planned_clean_load_actuals_for_set(config_set, years={2022})

    assert rows
    assert {row["kind"] for row in rows} == {"load"}
    assert cleaned_load_actuals_manifest_path_for_set(config_set).name == (
        "ALL_BAS_2007_2023_EIA930_LOAD_ACTUALS_cleaned_load_actuals_manifest.csv"
    )


def test_all_bas_load_forecast_dry_run_accepts_year_filter(capsys):
    exit_code = main(
        [
            "load",
            "forecast",
            "--config",
            "configs/ba/all_bas_2007_2059_load.yaml",
            "--years",
            "2007",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Region: ALL_BAS_2007_2059" in captured.out
    assert "Year filter: 2007-2007 (1 year(s))" in captured.out
    assert "MISO_0027 load forecast 2007" in captured.out


def test_all_bas_wind_config_expands_without_direct_miso_subregions():
    config_set = load_config_set("configs/ba/all_bas_2007_2059_wind.yaml")
    configs = {config.region_code: config for config in config_set.configs}

    assert config_set.label == "ALL_BAS_2007_2059_WIND"
    assert {"MISO", "SWPP"}.issubset(configs)
    assert "MISO_0027" not in configs
    assert configs["MISO"].settings["renewables"]["miso_subregions"] is True
    assert configs["SWPP"].settings["renewables"]["miso_subregions"] is False
    assert configs["SWPP"].target_years[0] == 2007
    assert configs["SWPP"].target_years[-1] == 2059

    rows = planned_weighted_cf_for_set(config_set, years={2007}, kinds={"wind"})
    row_regions = [str(row["region_code"]) for row in rows]
    miso_subregions = {region for region in row_regions if region.startswith("MISO_")}

    assert len(rows) == len(config_set.configs) + len(miso_subregions)
    assert "MISO" in row_regions
    assert "MISO_0027" in row_regions
    assert "SWPP" in row_regions
    assert row_regions.count("MISO_0027") == 1


def test_all_bas_2007_2023_renewables_config_uses_regridded_source_of_record():
    config_set = load_config_set("configs/ba/all_bas_2007_2023_renewables.yaml")
    configs = {config.region_code: config for config in config_set.configs}
    mapping_root = Path("inputs/regridded_points/eia860_2024_operable")
    expected_regions = {
        path.stem.rsplit("_", 1)[0]
        for pattern in ("*_wtk.csv", "*_bchrrr.csv", "*_nsrdb.csv")
        for path in mapping_root.glob(pattern)
    }

    assert config_set.label == "ALL_BAS_2007_2023_RENEWABLES"
    assert set(configs) == expected_regions
    assert {"AVRN", "CPLW", "GRIS", "GWA", "MISO", "WWA"}.issubset(configs)
    assert "MISO_0027" not in configs
    assert configs["MISO"].settings["renewables"]["miso_subregions"] is True
    assert configs["AVRN"].target_years[0] == 2007
    assert configs["AVRN"].target_years[-1] == 2023

    rows = planned_weighted_cf_for_set(config_set, years={2023}, kinds={"solar"})
    row_regions = [str(row["region_code"]) for row in rows]

    assert "MISO" in row_regions
    assert "MISO_0027" in row_regions
    assert "AVRN" in row_regions
    assert row_regions.count("MISO_0027") == 1


def test_all_bas_taiesm1_renewable_site_weather_configs_cover_2000_2099():
    cases = [
        ("configs/ba/all_bas_2000_2099_taiesm1_wind.yaml", "wind"),
        ("configs/ba/all_bas_2000_2099_taiesm1_solar.yaml", "solar"),
    ]

    for config_path, kind in cases:
        config_set = load_config_set(config_path)
        mapping_root = Path("inputs/regridded_points/eia860_2024_operable")
        expected_regions = {
            path.name.split(f"_sup3rcc_{kind}_taiesm1_", 1)[0]
            for path in mapping_root.glob(f"*_sup3rcc_{kind}_taiesm1_*.csv")
        }
        region_codes = {config.region_code for config in config_set.configs}
        assert region_codes == expected_regions
        assert "AVRN" in region_codes
        assert config_set.first.target_years[0] == 2000
        assert config_set.first.target_years[-1] == 2099
        assert config_set.first.source_windows[0].source_label == "taiesm1_historical_v022"
        assert config_set.first.source_windows[1].source_label == "taiesm1_ssp245_v022"

        rows = planned_site_weather_downloads_for_set(
            config_set,
            years={2000, 2014, 2015, 2099},
            kinds={kind},
        )

        assert rows
        assert "AVRN" in {row["region_code"] for row in rows}
        assert {row["year"] for row in rows} == {2000, 2014, 2015, 2099}
        assert {row["mapping_status"] for row in rows} == {"ok"}
        assert all(f"{kind}_taiesm1_" in str(row["mapping_csv"]) for row in rows)
        assert all("eia860_2024_operable" in str(row["output_h5"]) for row in rows)
        assert all(
            "conus_taiesm1_historical_r1i1p1f1/v0.2.2" in str(row["resource_path"])
            for row in rows
            if row["year"] <= 2014
        )
        assert all(
            "conus_taiesm1_ssp245_r1i1p1f1/v0.2.2" in str(row["resource_path"])
            for row in rows
            if row["year"] >= 2015
        )


def test_all_bas_weighted_cf_dry_run_includes_miso_subregions_and_swpp(capsys):
    exit_code = main(
        [
            "weighted-cf",
            "compute",
            "--config",
            "configs/ba/all_bas_2007_2059_wind.yaml",
            "--years",
            "2007",
            "--kind",
            "wind",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Region: ALL_BAS_2007_2059_WIND" in captured.out
    assert "MISO_0027 weighted wind CF 2007" in captured.out
    assert "SWPP weighted wind CF 2007" in captured.out


def test_cli_sam_file_overrides_update_site_cf_paths():
    config = load_config("configs/ba/miso_pilot.yaml")
    _apply_sam_file_overrides(
        config,
        Namespace(
            wind_sam_file="configs/sam/wind_gen_custom_losses_v1.json",
            solar_sam_file=None,
        ),
    )
    selection = selections_for_year(config.source_windows, 2022)[0]

    assert config.settings["renewables"]["wind_sam_file"] == "configs/sam/wind_gen_custom_losses_v1.json"
    assert site_cf_h5_path(config, selection, kind="wind", source="bchrrr").relative_to(
        config.local_data_root
    ) == Path(
        "site_cf/wtk/bchrrr/v1.0.0/eia860_2024_operable/"
        "wind_gen_custom_losses_v1/MISO_wind_bchrrr_2022.h5"
    )


def test_county_weather_config_is_national_not_ba_specific():
    config = load_county_weather_config("configs/national/county_weather.yaml")
    assert config.region_code == "CONUS"
    assert config.geography_type == "county_weather"
    assert config.source_windows
    assert config.target_years == tuple(
        sorted({year for window in config.source_windows for year in window.years})
    )
    assert config.settings["load"]["mode"] == "none"
    assert county_weather_manifest_path(config).name == "county_weather_manifest.csv"


def test_county_weather_config_can_set_hsds_profile_by_source(tmp_path):
    path = tmp_path / "county_weather.yaml"
    path.write_text(
        """
county_weather:
  sources:
    - source: bchrrr
      years: [2022]
      hsds_profile: private
    - source: nsrdb
      years: [2022]
      hsds_profile: public
""",
        encoding="utf-8",
    )
    config = load_county_weather_config(path)
    assert [(window.load_weather_source, window.hsds_profile) for window in config.source_windows] == [
        ("bchrrr", "private"),
        ("nsrdb", "public"),
    ]


def test_county_weather_download_requires_county_weather_config():
    with pytest.raises(ConfigError):
        load_county_weather_config("configs/ba/swpp_pilot.yaml")


def test_county_weather_download_dry_run_prints_file_paths(capsys):
    config = load_county_weather_config("configs/national/county_weather.yaml")
    year = config.target_years[0]
    planned = planned_county_weather_downloads(config, years={year})
    exit_code = main(
        [
            "county-weather",
            "download",
            "--config",
            "configs/national/county_weather.yaml",
            "--years",
            str(year),
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "County-weather download dry run" in captured.out
    assert f"Files planned: {len(planned)}" in captured.out
    for row in planned:
        assert str(row["output_file"]) in captured.out
    assert "reads variables:" in captured.out
    assert "writes:" in captured.out
    assert "Nothing was downloaded" in captured.out


def test_site_weather_download_dry_run_prints_file_paths(capsys):
    config = load_config("configs/ba/miso_pilot.yaml")
    target_year = _example_target_year(config)
    exit_code = main(
        [
            "site-weather",
            "download",
            "--config",
            "configs/ba/miso_pilot.yaml",
            "--years",
            str(target_year),
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Site-weather download dry run" in captured.out
    assert "Files planned: 2" in captured.out
    assert f"MISO wind bchrrr {target_year}" in captured.out
    assert f"MISO_wind_{target_year}.h5" in captured.out
    assert f"MISO_solar_{target_year}.h5" in captured.out
    assert "reads variables:" in captured.out
    assert "mapping:" in captured.out
    assert "Nothing was downloaded" in captured.out


def test_site_weather_download_kind_filter_prints_only_requested_kind(capsys):
    config = load_config("configs/ba/miso_pilot.yaml")
    target_year = _example_target_year(config)
    exit_code = main(
        [
            "site-weather",
            "download",
            "--config",
            "configs/ba/miso_pilot.yaml",
            "--years",
            str(target_year),
            "--kind",
            "solar",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Files planned: 1" in captured.out
    assert f"MISO_solar_{target_year}.h5" in captured.out
    assert f"MISO_wind_{target_year}.h5" not in captured.out


def test_swpp_config_is_standalone_ba_without_miso_subregions():
    config = load_config("configs/ba/swpp_pilot.yaml")
    selection_2023 = selections_for_year(config.source_windows, 2023)[0]

    assert config.region_code == "SWPP"
    assert config.target_years == (2022, 2023)
    assert use_miso_load_subregions(config) is False
    assert use_miso_renewable_subregions(config) is False
    assert miso_subregion_load_components(config) == []
    assert miso_renewable_subregion_configs(config) == []
    assert resolve_config_path(config, "{inputs_root}/load_actuals/SWPP_hourly_load.csv").exists()
    assert resolve_config_path(
        config,
        "{inputs_root}/regridded_points/eia860_2024_operable/SWPP_bchrrr.csv",
    ).exists()
    assert resolve_config_path(
        config,
        "{inputs_root}/regridded_points/eia860_2024_operable/SWPP_nsrdb.csv",
    ).exists()
    assert weather_h5_path(config, kind="wind", source="bchrrr", year=2022).name == "SWPP_wind_2022.h5"
    assert weighted_cf_output_path(config, selection_2023, kind="wind").name == (
        "SWPP_wind_bchrrr_2023.csv"
    )
    assert load_output_path(config, selection_2023).name == (
        "SWPP_bchrrr_nsrdb_2023.csv"
    )


def test_only_miso_regridded_inputs_keep_miso_lrz_column():
    input_dir = Path("inputs/regridded_points")
    bad_files = []
    miso_files_with_lrz = []
    for path in input_dir.rglob("*.csv"):
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if not lines:
            continue
        header = lines[0]
        columns = header.split(",")
        has_lrz = "miso_lrz" in columns
        is_miso = path.name.startswith("MISO_") or "_MISO_" in path.name
        if has_lrz and is_miso:
            miso_files_with_lrz.append(path.name)
        if has_lrz and not is_miso:
            bad_files.append(path.name)

    assert miso_files_with_lrz
    assert bad_files == []


def test_eia860_merge_writes_short_filtered_ba_files(tmp_path):
    plant_common = {
        "Utility ID": 1,
        "Utility Name": "Utility",
        "State": "KS",
        "County": "County",
        "Sector": "Electric Utility",
        "Sector Name": "Electric Utility",
        "City": "Town",
        "Zip": "00000",
        "Street Address": "1 Main",
        "Latitude": 38.0,
        "Longitude": -97.0,
        "NERC Region": "MRO",
        "Balancing Authority Name": "Southwest Power Pool",
        "Transmission or Distribution System Owner": "Owner",
        "Transmission or Distribution System Owner ID": 2,
        "Transmission or Distribution System Owner State": "KS",
        "Grid Voltage (kV)": 230,
        "RTO/ISO LMP Node Designation": "",
    }
    plants = pd.DataFrame(
        [
            {
                **plant_common,
                "Plant Code": 10,
                "Plant Name": "Wind Plant",
                "Balancing Authority Code": "SWPP",
            },
            {
                **plant_common,
                "Plant Code": 11,
                "Plant Name": "Solar Plant",
                "Balancing Authority Code": "MISO",
            },
        ]
    )
    generator_common = {
        "Utility ID": 1,
        "Utility Name": "Utility",
        "State": "KS",
        "County": "County",
        "Sector": "Electric Utility",
        "Sector Name": "Electric Utility",
        "Nameplate Power Factor": 1.0,
        "Summer Capacity (MW)": 9.0,
        "Winter Capacity (MW)": 9.0,
        "Minimum Load (MW)": 0,
        "Operating Month": 1,
        "Operating Year": 2022,
        "Planned Retirement Month": np.nan,
        "Planned Retirement Year": np.nan,
    }
    generators = pd.DataFrame(
        [
            {
                **generator_common,
                "Plant Code": 10,
                "Plant Name": "Wind Plant",
                "Technology": "Onshore Wind Turbine",
                "Nameplate Capacity (MW)": 10.0,
                "Generator ID": "W1",
            },
            {
                **generator_common,
                "Plant Code": 11,
                "Plant Name": "Solar Plant",
                "Technology": "Solar Photovoltaic",
                "Nameplate Capacity (MW)": 20.0,
                "Generator ID": "S1",
            },
            {
                **generator_common,
                "Plant Code": 10,
                "Plant Name": "Wind Plant",
                "Technology": "Batteries",
                "Nameplate Capacity (MW)": 5.0,
                "Generator ID": "B1",
            },
        ]
    )

    merged = merge_plant_generator_frames(plants, generators, status="Operable")
    written = write_filtered_ba_files(
        merged,
        year=2022,
        status="Operable",
        ba_codes=["SWPP", "MISO"],
        output_dir=tmp_path,
    )

    assert set(merged["Technology"]) == {"Onshore Wind Turbine", "Solar Photovoltaic"}
    assert sorted(path.name for path in written) == [
        "eia_860_2022_MISO_operable.csv",
        "eia_860_2022_SWPP_operable.csv",
    ]
    assert filtered_filename(2022, "swpp", "Operable") == "eia_860_2022_SWPP_operable.csv"
    assert infer_ba_from_filtered_path(tmp_path / "eia_860_2022_SWPP_operable.csv", 2022, "Operable") == "SWPP"
    assert parse_ba_list(["MISO,SWPP", "MISO"]) == ["MISO", "SWPP"]


def test_eia860_regrid_table_sums_nameplate_by_nearest_gid():
    filtered = pd.DataFrame(
        {
            "Technology": ["Onshore Wind Turbine", "Onshore Wind Turbine", "Solar Photovoltaic"],
            "Latitude": [38.0, 38.01, 39.0],
            "Longitude": [-97.0, -97.01, -98.0],
            "Nameplate Capacity (MW)": [10.0, 20.0, 50.0],
        }
    )
    meta = pd.DataFrame(
        {
            "gid": [10, 11],
            "latitude": [38.0, 40.0],
            "longitude": [-97.0, -100.0],
            "elevation": [300, 400],
            "offshore": [0, 0],
            "country": ["United States", "United States"],
            "state": ["KS", "KS"],
            "county": ["Sample County", "Other County"],
            "timezone": [-6, -6],
        }
    )
    fips = pd.DataFrame(
        {
            "state_abbreviation": ["KS"],
            "county_norm": ["sample"],
            "county_FIPS": ["20001"],
        }
    )
    spec = RegridSourceSpec(
        source="bchrrr",
        hsds_source="bchrrr",
        grid_year=2019,
        technologies=("Onshore Wind Turbine",),
        meta_fields=(
            "latitude",
            "longitude",
            "elevation",
            "offshore",
            "country",
            "state",
            "county",
            "timezone",
        ),
    )

    table = build_regridded_table(
        filtered,
        ba_code="SWPP",
        spec=spec,
        meta=meta,
        fips_df=fips,
        state_lookup={"kansas": "KS"},
    )

    assert list(table["bchrrr_gid"]) == [10]
    assert list(table["bchrrr_nameplate"]) == [30.0]
    assert list(table["bchrrr_county_FIPS_Code"]) == ["20001"]
    assert "miso_lrz" not in table.columns
    assert regridded_filename(2022, "swpp", "bchrrr", "Operable") == "SWPP_bchrrr.csv"


def test_eia860_regrid_table_writes_header_only_for_any_ba_without_sites():
    filtered = pd.DataFrame(
        {
            "Technology": ["Solar Photovoltaic"],
            "Latitude": [39.0],
            "Longitude": [-98.0],
            "Nameplate Capacity (MW)": [50.0],
        }
    )
    meta = pd.DataFrame(
        {
            "gid": [10],
            "latitude": [38.0],
            "longitude": [-97.0],
        }
    )
    fips = pd.DataFrame(
        {
            "state_abbreviation": ["KS"],
            "county_norm": ["sample"],
            "county_FIPS": ["20001"],
        }
    )
    spec = RegridSourceSpec(
        source="bchrrr",
        hsds_source="bchrrr",
        grid_year=2019,
        technologies=("Onshore Wind Turbine",),
        meta_fields=("latitude", "longitude"),
    )

    table = build_regridded_table(
        filtered,
        ba_code="SWPP",
        spec=spec,
        meta=meta,
        fips_df=fips,
        state_lookup={"kansas": "KS"},
    )

    assert table.empty
    assert list(table.columns) == [
        "bchrrr_gid",
        "bchrrr_nameplate",
        "bchrrr_lat",
        "bchrrr_lon",
        "bchrrr_county_FIPS_Code",
    ]


def test_eia860_compare_preserves_text_columns_exactly(tmp_path):
    reference = tmp_path / "reference.csv"
    candidate = tmp_path / "candidate.csv"
    bad_candidate = tmp_path / "bad.csv"
    pd.DataFrame(
        {
            "bchrrr_gid": [1],
            "bchrrr_nameplate": [10.0],
            "bchrrr_county_FIPS_Code": ["01001"],
        }
    ).to_csv(reference, index=False)
    pd.DataFrame(
        {
            "bchrrr_gid": [1],
            "bchrrr_nameplate": [10.0],
            "bchrrr_county_FIPS_Code": ["01001"],
        }
    ).to_csv(candidate, index=False)
    pd.DataFrame(
        {
            "bchrrr_gid": [1],
            "bchrrr_nameplate": [10.0],
            "bchrrr_county_FIPS_Code": ["1001"],
        }
    ).to_csv(bad_candidate, index=False)

    good = compare_csv_pair(candidate, reference)
    bad = compare_csv_pair(bad_candidate, reference)

    assert good["data_match"] is True
    assert bad["data_match"] is False
    assert "text differs" in bad["detail"]


def test_eia860_compare_requires_canonical_reference_paths(tmp_path):
    candidate_dir = tmp_path / "candidate"
    reference_dir = tmp_path / "reference"
    candidate = candidate_dir / "eia860_2022_operable" / "SWPP_bchrrr.csv"
    reference = reference_dir / "eia_860_2022_SWPP_bchrrr_operable_regridded.csv"
    candidate.parent.mkdir(parents=True)
    reference.parent.mkdir(parents=True)
    frame = pd.DataFrame({"bchrrr_gid": [1], "bchrrr_nameplate": [10.0]})
    frame.to_csv(candidate, index=False)
    frame.to_csv(reference, index=False)

    report = compare_regridded_dirs(candidate_dir, reference_dir)

    assert report.loc[0, "reference_path"] == str(reference_dir / candidate.relative_to(candidate_dir))
    assert bool(report.loc[0, "reference_exists"]) is False
    assert bool(report.loc[0, "data_match"]) is False
    assert report.loc[0, "detail"] == "missing reference"


def test_eia860_compare_rejects_extra_miso_lrz_column(tmp_path):
    candidate = tmp_path / "candidate.csv"
    reference = tmp_path / "reference.csv"
    pd.DataFrame({"bchrrr_gid": [1], "bchrrr_nameplate": [10.0]}).to_csv(candidate, index=False)
    pd.DataFrame({"bchrrr_gid": [1], "bchrrr_nameplate": [10.0], "miso_lrz": [""]}).to_csv(
        reference,
        index=False,
    )

    result = compare_csv_pair(candidate, reference)

    assert result["columns_match"] is False
    assert result["data_match"] is False


def test_eia860_compare_sorts_duplicate_gids_by_all_columns(tmp_path):
    candidate = tmp_path / "candidate.csv"
    reference = tmp_path / "reference.csv"
    pd.DataFrame(
        {
            "nsrdb_gid": [1, 1],
            "nsrdb_nameplate": [5.0, 10.0],
            "nsrdb_state": ["MA", "VT"],
        }
    ).to_csv(candidate, index=False)
    pd.DataFrame(
        {
            "nsrdb_gid": [1, 1],
            "nsrdb_nameplate": [10.0, 5.0],
            "nsrdb_state": ["VT", "MA"],
        }
    ).to_csv(reference, index=False)

    result = compare_csv_pair(candidate, reference)

    assert result["data_match"] is True


def test_eia860_scripts_are_small_entrypoints():
    scripts = [
        Path("preprocessing/merge_eia860.py"),
        Path("preprocessing/regrid_eia860.py"),
        Path("preprocessing/compare_regridded.py"),
        Path("preprocessing/run_eia860_preprocess.py"),
    ]
    assert all(path.exists() for path in scripts)


def test_eia860_runner_expands_all_confirmed_sup3rcc_models():
    args = build_eia860_runner_parser().parse_args(["--year", "2024", "--all-sources"])

    jobs = _regrid_jobs(args)

    assert jobs[0].sources == ("wtk", "bchrrr", "nsrdb")
    assert len(jobs) == 15
    assert jobs[1].sources == ("sup3rcc_wind", "sup3rcc_solar")
    assert jobs[1].climate_model == "conus_ecearth3_ssp585_r1i1p1f1"
    assert jobs[1].source_label == "ecearth3_ssp585"
    assert jobs[-1].climate_model == "conus_taiesm1_ssp245_r1i1p1f1/v0.2.2"
    assert jobs[-1].source_label == "taiesm1_ssp245_v022"
    assert jobs[-1].grid_year == 2015


def test_pilot_path_contracts_are_flat_and_product_named():
    miso = load_config("configs/ba/miso_pilot.yaml")
    swpp = load_config("configs/ba/swpp_pilot.yaml")
    miso_selection = selections_for_year(miso.source_windows, 2022)[0]
    swpp_selection = selections_for_year(swpp.source_windows, 2022)[0]
    miso_child = miso_renewable_subregion_configs(miso)[0]

    assert county_weather_h5_path(miso, source="bchrrr", year=2022).relative_to(miso.local_data_root) == Path(
        "county_weather/wtk/bchrrr/v1.0.0/bchrrr_conus_2022.h5"
    )
    assert weather_h5_path(miso, kind="wind", source="bchrrr", year=2022).relative_to(
        miso.local_data_root
    ) == Path("site_weather/wtk/bchrrr/v1.0.0/eia860_2024_operable/MISO_wind_2022.h5")
    assert site_cf_h5_path(miso, miso_selection, kind="wind", source="bchrrr").relative_to(
        miso.local_data_root
    ) == Path(
        "site_cf/wtk/bchrrr/v1.0.0/eia860_2024_operable/"
        "wind_gen_standard_no_losses_2/MISO_wind_bchrrr_2022.h5"
    )
    assert weighted_cf_output_path(miso_child, miso_selection, kind="solar").relative_to(
        miso.local_data_root
    ) == Path(
        "ba_cf/nsrdb/GOES/aggregated/v4.0.0/eia860_2024_operable/"
        "i_pvwattsv8_single_axis_backtracking_no_losses/MISO_0001_solar_nsrdb_2022.csv"
    )
    assert load_output_path(miso, miso_selection).relative_to(miso.local_data_root) == Path(
        "ba_load/mixed/bchrrr_nsrdb/MISO_bchrrr_nsrdb_2022.csv"
    )
    assert weather_h5_path(swpp, kind="solar", source="nsrdb", year=2022).relative_to(swpp.local_data_root) == Path(
        "site_weather/nsrdb/GOES/aggregated/v4.0.0/eia860_2024_operable/SWPP_solar_2022.h5"
    )
    assert weighted_cf_output_path(swpp, swpp_selection, kind="wind").relative_to(swpp.local_data_root) == Path(
        "ba_cf/wtk/bchrrr/v1.0.0/eia860_2024_operable/"
        "wind_gen_standard_no_losses_2/SWPP_wind_bchrrr_2022.csv"
    )
    assert load_output_path(swpp, swpp_selection).relative_to(swpp.local_data_root) == Path(
        "ba_load/mixed/bchrrr_nsrdb/SWPP_bchrrr_nsrdb_2022.csv"
    )


def test_sup3rcc_versioned_paths_include_model_slug(tmp_path):
    model = "conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2"
    config = normalize_config(
        {
            "region_code": "SWPP",
            "target_years": [2015],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "sup3rcc_ecearth3cc_v022": [
                    {
                        "years": [2015],
                        "wind_source": "sup3rcc_wind",
                        "solar_source": "sup3rcc_solar",
                        "load_weather_source": "sup3rcc",
                        "climate_model": model,
                    }
                ]
            },
        },
        base_dir=tmp_path,
    )
    selection = selections_for_year(config.source_windows, 2015)[0]
    model_slug = "ecearth3cc_ssp245_v022"
    source_slug = f"sup3rcc_{model_slug}"

    assert county_weather_h5_path(config, source="sup3rcc", year=2015, climate_model=model).relative_to(
        config.local_data_root
    ) == Path("county_weather/sup3rcc/conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2/sup3rcc_conus_ecearth3cc_ssp245_r1i1p1f1_2015.h5")
    assert weather_h5_path(config, kind="wind", source="sup3rcc_wind", year=2015, climate_model=model).relative_to(
        config.local_data_root
    ) == Path("site_weather/sup3rcc/conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2/eia860_2024_operable/SWPP_wind_2015.h5")
    assert site_cf_h5_path(config, selection, kind="wind", source="sup3rcc_wind").relative_to(
        config.local_data_root
    ) == Path(
        "site_cf/sup3rcc/conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2/eia860_2024_operable/"
        f"wind_gen_standard_no_losses_2/SWPP_wind_{source_slug}_2015.h5"
    )
    assert load_weather_path(config, selection).relative_to(config.local_data_root) == Path(
        f"ba_weather/sup3rcc/conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2/SWPP_{source_slug}_2015.csv"
    )
    assert load_output_path(config, selection).relative_to(config.local_data_root) == Path(
        f"ba_load/sup3rcc/conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2/SWPP_{source_slug}_2015.csv"
    )
    assert weighted_cf_output_path(config, selection, kind="solar").relative_to(config.local_data_root) == Path(
        "ba_cf/sup3rcc/conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2/eia860_2024_operable/"
        f"i_pvwattsv8_single_axis_backtracking_no_losses/SWPP_solar_{source_slug}_2015.csv"
    )
    assert regridded_source_slug("sup3rcc_wind", model) == f"sup3rcc_wind_{model_slug}"
    assert regridded_points_relative_path(config, "SWPP", "sup3rcc_wind", model).relative_to(
        Path("eia860_2024_operable")
    ) == Path(f"SWPP_sup3rcc_wind_{model_slug}.csv")


def test_sup3rcc_registry_uses_hsds_confirmed_models():
    specs = {spec.path: spec for spec in SUP3RCC_MODEL_SPECS}

    assert len(specs) == 14
    assert "conus_ecearth3cc_ssp245_r1i1p1f1" not in specs
    assert specs["conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2"].first_year == 2015
    assert specs["conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2"].last_year == 2059
    assert specs["conus_mriesm20_ssp585_r1i1p1f1"].shortname == "mriesm20_ssp585"
    assert specs["conus_mriesm20_ssp585_r1i1p1f1/v0.2.2"].shortname == "mriesm20_ssp585_v022"
    assert specs["conus_taiesm1_ssp245_r1i1p1f1/v0.2.2"].last_year == 2099
    assert (
        resource_path(
            "sup3rcc",
            2015,
            climate_model="conus_taiesm1_ssp245_r1i1p1f1/v0.2.2",
        )
        == "/nrel/sup3rcc/conus_taiesm1_ssp245_r1i1p1f1/v0.2.2/sup3rcc_conus_taiesm1_ssp245_r1i1p1f1_2015.h5"
    )
    assert sup3rcc_model_shortname("conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2") == "ecearth3cc_ssp245_v022"


def test_miso_subregion_flags_reject_non_miso_regions():
    load_config_data = {
        "region_code": "SWPP",
        "target_years": [2022],
        "forecast_cases": {
            "historical_reference": [
                {
                    "years": [2022],
                    "wind_source": "bchrrr",
                    "solar_source": "nsrdb",
                    "load_weather_source": "bchrrr_nsrdb",
                }
            ]
        },
        "load": {"miso_subregions": True},
    }
    renewable_config_data = {
        **load_config_data,
        "load": {},
        "renewables": {"miso_subregions": True},
    }

    with pytest.raises(ValueError, match="region_code: MISO"):
        use_miso_load_subregions(normalize_config(load_config_data))
    with pytest.raises(ValueError, match="region_code: MISO"):
        use_miso_renewable_subregions(normalize_config(renewable_config_data))


def test_weather_inputs_route_miso_pilot_sources():
    config = load_config("configs/ba/miso_pilot.yaml")
    target_year = _example_target_year(config)
    selections = weather_selections(config)
    output_paths = [
        str(weather_h5_path(config, kind="wind", source=selection.wind_source, year=selection.year))
        for selection in selections
    ]
    output_paths.extend(
        str(weather_h5_path(config, kind="solar", source=selection.solar_source, year=selection.year))
        for selection in selections
    )
    years = {selection.year for selection in selections}
    assert any(
        str(
            Path("site_weather")
            / "wtk"
            / "bchrrr"
            / "v1.0.0"
            / "eia860_2024_operable"
            / f"MISO_wind_{target_year}.h5"
        )
        in path
        for path in output_paths
    )
    assert any(
        str(
            Path("site_weather")
            / "nsrdb"
            / "GOES"
            / "aggregated"
            / "v4.0.0"
            / "eia860_2024_operable"
            / f"MISO_solar_{target_year}.h5"
        )
        in path
        for path in output_paths
    )
    assert set(config.target_years).issubset(years)
    assert set(config.settings["load"]["tell_training_years"]).issubset(years)
    assert load_weather_dataset_sources(selections[-1].load_weather_source) == ("bchrrr", "nsrdb")


def test_miso_config_uses_2024_installed_generation_regrids():
    config = load_config("configs/ba/miso_pilot.yaml")
    output_paths = [
        str(
            config.paths["inputs_root"]
            / "regridded_points"
            / regridded_points_relative_path(config, config.region_code, source)
        )
        for source in ("bchrrr", "nsrdb")
    ]

    assert config.region_code == "MISO"
    assert config.target_years
    assert any("eia860_2024_operable" in path and "MISO_bchrrr.csv" in path for path in output_paths)
    assert any("eia860_2024_operable" in path and "MISO_nsrdb.csv" in path for path in output_paths)
    assert miso_site_map_path(config).name == "eia860_2024_operable_miso_subregions.xlsx"


def test_miso_load_plan_lists_direct_miso_and_subregion_forecasts():
    config = load_config("configs/ba/miso_pilot.yaml")
    target_year = _example_target_year(config)
    selection = selections_for_year(config.source_windows, target_year)[0]
    subregions = miso_subregion_load_components(config)
    subregion_configs = [miso_subregion_config(config, subregion) for subregion in subregions]
    subregion_paths = [str(load_output_path(child_config, selection)) for child_config in subregion_configs]
    target_configs = miso_load_configs(config)
    total_path = str(load_output_path(config, selection))

    assert len(subregion_configs) == 6
    assert [target.region_code for target in target_configs] == [
        "MISO",
        "MISO_0001",
        "MISO_0004",
        "MISO_0006",
        "MISO_0027",
        "MISO_0035",
        "MISO_8910",
    ]
    assert {child_config.region_code for child_config in subregion_configs} == {
        "MISO_0001",
        "MISO_0004",
        "MISO_0006",
        "MISO_0027",
        "MISO_0035",
        "MISO_8910",
    }
    assert config.region_code == "MISO"
    assert any(f"MISO_0001_bchrrr_nsrdb_{target_year}.csv" in path for path in subregion_paths)
    assert f"MISO_bchrrr_nsrdb_{target_year}.csv" in total_path


def test_miso_subregion_configs_apply_local_timezone_mapping():
    config = load_config("configs/ba/miso_pilot.yaml")
    subregion_configs = [
        miso_subregion_config(config, subregion)
        for subregion in miso_subregion_load_components(config)
    ]
    subregion_timezones = {
        child_config.region_code: child_config.settings["load"]["local_timezone"]
        for child_config in subregion_configs
    }

    assert subregion_timezones["MISO_0001"] == "America/Chicago"
    assert subregion_timezones["MISO_0006"] == "America/New_York"
    assert subregion_timezones["MISO_0027"] == "America/New_York"


def test_artifact_names_are_standardized_for_miso():
    config = load_config("configs/ba/miso_pilot.yaml")
    renewable_child = miso_renewable_subregion_configs(config)[0]
    target_year = _example_target_year(config)
    selection = selections_for_year(config.source_windows, target_year)[0]
    paths = [
        weather_h5_path(config, kind="wind", source="bchrrr", year=target_year),
        weather_h5_path(config, kind="solar", source="nsrdb", year=target_year),
        site_cf_h5_path(config, selection, kind="wind", source="bchrrr"),
        weighted_cf_output_path(renewable_child, selection, kind="wind"),
        weighted_cf_output_path(renewable_child, selection, kind="solar"),
        load_output_path(config, selection),
    ]

    assert [path.name for path in paths] == [
        f"MISO_wind_{target_year}.h5",
        f"MISO_solar_{target_year}.h5",
        f"MISO_wind_bchrrr_{target_year}.h5",
        f"MISO_0001_wind_bchrrr_{target_year}.csv",
        f"MISO_0001_solar_nsrdb_{target_year}.csv",
        f"MISO_bchrrr_nsrdb_{target_year}.csv",
    ]
    assert all("__" not in path.name for path in paths)
    assert all(str(target_year) in path.name for path in paths)


def test_miso_publication_options_use_attached_window():
    config = load_config("configs/ba/miso_pilot.yaml")
    options = _publication_options_from_config(
        config,
        project_root=Path.cwd(),
        output_dir=Path.cwd() / "out",
        compare_dir=None,
        input_source="wxdata",
    )

    assert options.display_label == "MISO"
    assert options.generation_ba_code == "MISO"
    assert options.load_ba_code == "MISO"
    assert options.focus_year == 2023
    assert options.window_start == "2023-01-01 00:00:00"
    assert options.window_end == "2023-01-31 23:59:59"
    assert options.window_title == "MISO Actual vs. Modeled Wind, Solar, and Load"


def test_publication_miso_total_component_codes_use_ba_code():
    options = PublicationVerificationOptions(
        project_root=Path.cwd(),
        output_dir=Path.cwd() / "out",
        load_ba_code="MISO_TOTAL",
    )

    assert _load_component_codes(options) == (
        "MISO_0001",
        "MISO_0004",
        "MISO_0006",
        "MISO_0027",
        "MISO_0035",
        "MISO_8910",
    )


def test_publication_wxdata_cf_is_converted_to_mw_with_nameplate(tmp_path):
    config = normalize_config(
        {
            "region_code": "SWPP",
            "target_years": [2022],
            "local_data_root": str(tmp_path / "local"),
            "inputs_root": str(tmp_path / "inputs"),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "renewables": {"generator_source": "eia860_2022", "generator_status": "operable"},
        },
        base_dir=tmp_path,
    )
    selection = selections_for_year(config.source_windows, 2022)[0]
    regrid_path = (
        config.paths["inputs_root"]
        / "regridded_points"
        / regridded_points_relative_path(config, "SWPP", "bchrrr")
    )
    regrid_path.parent.mkdir(parents=True)
    pd.DataFrame({"bchrrr_gid": [1, 2], "bchrrr_nameplate": [10.0, 30.0]}).to_csv(
        regrid_path,
        index=False,
    )
    cf_path = weighted_cf_output_path(config, selection, kind="wind")
    cf_path.parent.mkdir(parents=True)
    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            "wind_cf": [0.25, 0.50],
        }
    ).to_csv(cf_path, index=False)

    frame = _read_wxdata_weighted_cf_mw(config, "wind", 2022)

    assert list(frame["modeled_mw"]) == [10.0, 20.0]


def test_actuals_plan_adds_tell_training_load_only():
    config = load_config("configs/ba/miso_pilot.yaml")
    target_year = _example_target_year(config)
    requests = actual_requests(config)
    request_lookup = {(year, kind): purpose for year, kind, purpose in requests}
    assert (2019, "load", "tell_training") in requests
    assert "target" in request_lookup[(target_year, "load")]
    assert (target_year, "wind", "target") in requests
    assert (2019, "wind", "target") not in requests


def test_weather_selections_use_tell_input_years():
    config = load_config("configs/ba/miso_pilot.yaml")
    selections = weather_selections(config)
    assert [selection.year for selection in selections] == [2019, 2020, 2021, 2022, 2023]


def test_site_weather_download_uses_target_years_only(tmp_path, monkeypatch):
    config = normalize_config(
        {
            "region_code": "MISO",
            "target_years": [2022, 2023],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "year_range": [2019, 2023],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {"tell_training_years": [2019, 2020, 2021, 2022, 2023]},
        },
        base_dir=tmp_path,
    )
    calls = []

    def fake_download_site_weather_h5(*_args, selection, kind, source, **_kwargs):
        calls.append((selection.year, kind, source))
        return {
            "region_code": "MISO",
            "year": selection.year,
            "forecast_case": selection.forecast_case,
            "kind": kind,
            "source": source,
            "status": "ok",
        }

    monkeypatch.setattr(
        "wxdata.site_weather.download_site_weather_h5",
        fake_download_site_weather_h5,
    )

    manifest = download_site_weather(config)

    assert manifest.exists()
    assert {year for year, _kind, _source in calls} == {2022, 2023}
    assert len(calls) == 4


def test_site_weather_download_writes_total_miso_h5s(tmp_path, monkeypatch):
    config = normalize_config(
        {
            "region_code": "MISO",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "renewables": {"miso_subregions": True},
        },
        base_dir=tmp_path,
    )
    calls = []

    def fake_download_site_weather_h5(target_config, *, selection, kind, source, **_kwargs):
        calls.append(
            (
                target_config.region_code,
                kind,
                weather_h5_path(target_config, kind=kind, source=source, year=selection.year).name,
            )
        )
        return {
            "region_code": target_config.region_code,
            "year": selection.year,
            "forecast_case": selection.forecast_case,
            "kind": kind,
            "source": source,
            "status": "ok",
        }

    monkeypatch.setattr(
        "wxdata.site_weather.download_site_weather_h5",
        fake_download_site_weather_h5,
    )

    download_site_weather(config)

    assert {region for region, _kind, _name in calls} == {"MISO"}
    assert ("MISO", "wind", "MISO_wind_2022.h5") in calls
    assert ("MISO", "solar", "MISO_solar_2022.h5") in calls
    assert len(calls) == 2


def test_weather_resource_paths_and_variables_are_legacy_compatible():
    assert resource_path("wtk", 2014) == "/nrel/wtk/conus/wtk_conus_2014.h5"
    assert resource_path("bchrrr", 2022) == "/nrel/wtk/bchrrr/v1.0.0/bchrrr_conus_2022.h5"
    assert resource_path("nsrdb", 2022) == "/nrel/nsrdb/GOES/aggregated/v4.0.0/nsrdb_2022.h5"
    assert list(load_county_variables_for("nsrdb")) == ["ghi"]
    assert list(load_county_variables_for("bchrrr")) == [
        "temperature_2m",
        "windspeed_10m",
        "relativehumidity_2m",
        "pressure_0m",
        "specifichumidity_2m",
    ]
    assert list(load_county_variables_for("wtk")) == [
        "temperature_2m",
        "windspeed_10m",
        "relativehumidity_2m",
        "pressure_0m",
    ]
    assert "ghi" not in load_county_variables_for("wtk")
    assert list(load_county_variables_for("sup3rcc")) == [
        "temperature_2m",
        "windspeed_10m",
        "relativehumidity_2m",
        "pressure_0m",
        "ghi",
    ]
    assert list(load_county_download_variables_for("bchrrr")) == [
        "temperature_2m",
        "windspeed_10m",
        "relativehumidity_2m",
        "pressure_0m",
        "specifichumidity_2m",
    ]
    assert load_county_variables_for("bchrrr")["specifichumidity_2m"] == ("specifichumidity_2m",)
    assert _county_dataset_candidates("specifichumidity_2m", "bchrrr") == ("specifichumidity_2m",)
    with pytest.raises(ValueError, match="Unsupported BA weather variable alias"):
        _county_dataset_candidates("q", "bchrrr")
    assert list(load_county_download_variables_for("wtk")) == [
        "temperature_2m",
        "windspeed_10m",
        "relativehumidity_2m",
        "pressure_0m",
    ]
    assert list(load_county_download_variables_for("sup3rcc")) == [
        "temperature_2m",
        "windspeed_10m",
        "relativehumidity_2m",
        "pressure_0m",
        "ghi",
    ]
    assert list(variables_for("wind", "bchrrr")) == [
        "temperature_2m",
        "pressure_0m",
        "windspeed_100m",
        "winddirection_100m",
    ]
    assert list(variables_for("solar", "nsrdb")) == [
        "dni",
        "dhi",
        "ghi",
        "air_temperature",
        "wind_speed",
    ]
    assert list(download_variables_for("solar", "sup3rcc")) == [
        "dni",
        "dhi",
        "ghi",
        "temperature_2m",
        "windspeed_10m",
    ]
    assert variables_for("solar", "sup3rcc")["air_temperature"] == ("temperature_2m",)


def test_weather_time_strings_are_hdf5_safe(tmp_path):
    values = _time_strings(["2022-01-01T00:00:00Z"])
    path = tmp_path / "time.h5"
    with h5py.File(path, "w") as h5_file:
        h5_file.create_dataset("time_utc", data=values, dtype=h5py.string_dtype("utf-8"))

    assert values == ["2022-01-01T00:00:00Z"]
    with h5py.File(path, "r") as h5_file:
        assert h5_file["time_utc"][0].decode() == "2022-01-01T00:00:00Z"


def test_nsrdb_time_selection_keeps_top_of_hour_rows():
    time_index = pd.date_range("2022-01-01T00:00:00Z", periods=6, freq="30min")
    selected, selection = _time_index_and_selection_for_source("nsrdb", time_index)
    values = np.arange(12).reshape(6, 2)

    assert selected.strftime("%Y-%m-%dT%H:%M:%SZ").tolist() == [
        "2022-01-01T00:00:00Z",
        "2022-01-01T01:00:00Z",
        "2022-01-01T02:00:00Z",
    ]
    assert selection == slice(0, 5, 2)
    assert np.array_equal(values[selection, :], values[[0, 2, 4], :])


def test_non_nsrdb_time_selection_keeps_top_of_hour_rows():
    time_index = pd.date_range("2022-01-01T00:00:00Z", periods=3, freq="h")
    selected, selection = _time_index_and_selection_for_source("bchrrr", time_index)

    assert selected.equals(pd.DatetimeIndex(pd.to_datetime(time_index, utc=True)))
    assert selection == slice(0, 3, 1)


def test_nsrdb_time_selection_rejects_irregular_top_of_hour_rows():
    time_index = pd.to_datetime(
        [
            "2022-01-01T00:00:00Z",
            "2022-01-01T00:30:00Z",
            "2022-01-01T01:00:00Z",
            "2022-01-01T02:00:00Z",
        ],
        utc=True,
    )

    with pytest.raises(ValueError, match="not regularly spaced"):
        _time_index_and_selection_for_source("nsrdb", time_index)


def test_partial_weather_h5_is_not_complete(tmp_path):
    path = tmp_path / "partial.h5"
    with h5py.File(path, "w") as h5_file:
        h5_file.create_dataset("time_utc", data=_time_strings(["2022-01-01T00:00:00Z"]))

    assert not _complete_weather_h5(path, {"ghi": ("ghi",)})


def test_complete_weather_h5_rejects_static_mapping_mismatch(tmp_path):
    path = tmp_path / "site_weather.h5"
    with h5py.File(path, "w") as h5_file:
        h5_file.create_dataset("time_utc", data=_time_strings(["2022-01-01T00:00:00Z"]))
        h5_file.create_dataset("gids", data=[1])
        h5_file.create_dataset("nameplate_mw", data=[10.0])
        h5_file.create_dataset("windspeed_100m", data=[[8.0]])

    mapping = RegriddedMapping(
        path=tmp_path / "mapping.csv",
        gids=np.array([2], dtype=np.int64),
        nameplate_mw=np.array([10.0]),
        frame=pd.DataFrame(
            {
                "sup3rcc_wind_gid": [2],
                "sup3rcc_wind_nameplate": [10.0],
                "sup3rcc_wind_lat": [41.0],
                "sup3rcc_wind_lon": [-93.0],
            }
        ),
    )

    assert not _complete_weather_h5(
        path,
        {"windspeed_100m": ("windspeed_100m",)},
        mapping=mapping,
        source="sup3rcc_wind",
        kind="wind",
    )


def test_hsds_server_limit_errors_are_retryable():
    assert _should_retry(RuntimeError("Detected OSError/IOError from h5pyd due to HSDS server limits"))


def test_miso_forecast_run_dry_run_prints_full_plan(capsys):
    exit_code = main(["forecast", "run", "--config", "configs/ba/miso_pilot.yaml"])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "data prepare" not in captured.out
    assert "county-weather download: MISO" not in captured.out
    assert "BA-weather aggregate dry run" in captured.out
    assert "Site-weather download dry run" in captured.out
    assert "Weighted-CF compute dry run" in captured.out


def test_eia_actuals_rows_align_to_complete_utc_hours():
    df = rows_to_hourly_frame(
        [{"period": "2022-01-01T01", "value": "10"}],
        start="2022-01-01T00",
        end="2022-01-01T02",
        output_column="wind_actual_mw",
    )
    assert list(df["time_utc"]) == [
        "2022-01-01T00:00:00Z",
        "2022-01-01T01:00:00Z",
        "2022-01-01T02:00:00Z",
    ]
    assert df["wind_actual_mw"].isna().sum() == 2
    assert df.loc[1, "wind_actual_mw"] == 10


def test_eia_actuals_specs_include_load_wind_solar():
    assert ACTUAL_SPECS["wind"].facet_value == "WND"
    assert ACTUAL_SPECS["solar"].facet_value == "SUN"
    assert ACTUAL_SPECS["load"].facet_value == "D"


def test_local_secret_file_supplies_api_keys(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    monkeypatch.delenv("HSDS_API_KEY", raising=False)
    local_config = tmp_path / "configs"
    local_config.mkdir()
    (local_config / "local.yaml").write_text(
        "api_keys:\n  eia: local-eia-key\n  hsds: local-hsds-key\n",
        encoding="utf-8",
    )
    config = _stage_config(tmp_path)

    assert resolve_api_key(config, "eia", env_var="EIA_API_KEY") == "local-eia-key"
    assert resolve_api_key(config, "hsds", env_var="HSDS_API_KEY") == "local-hsds-key"


def test_hsds_kwargs_uses_local_public_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HSDS_API_KEY", raising=False)
    local_config = tmp_path / "configs"
    local_config.mkdir()
    (local_config / "local.yaml").write_text(
        "\n".join(
            [
                "api_keys:",
                "  hsds: local-hsds-key",
                "hsds:",
                "  profile: public",
                "  public:",
                "    endpoint: https://developer.nlr.gov/api/hsds",
            ]
        ),
        encoding="utf-8",
    )
    kwargs = hsds_kwargs(_stage_config(tmp_path))

    assert kwargs["endpoint"] == "https://developer.nlr.gov/api/hsds"
    assert kwargs["api_key"] == "local-hsds-key"


def test_hsds_kwargs_uses_local_private_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HSDS_API_KEY", raising=False)
    local_config = tmp_path / "configs"
    local_config.mkdir()
    (local_config / "local.yaml").write_text(
        "\n".join(
            [
                "hsds:",
                "  profile: private",
                "  private:",
                "    endpoint: http://localhost:5101",
                "    username: local-user",
                "    password: local-pass",
                "    bucket: local-bucket",
            ]
        ),
        encoding="utf-8",
    )
    kwargs = hsds_kwargs(_stage_config(tmp_path))

    assert kwargs == {
        "endpoint": "http://localhost:5101",
        "username": "local-user",
        "password": "local-pass",
        "bucket": "local-bucket",
    }


class _FakeHsdsResource:
    def __init__(self, time_index, datasets):
        self.time_index = pd.DatetimeIndex(pd.to_datetime(time_index, utc=True))
        self.datasets = {key: np.asarray(value) for key, value in datasets.items()}
        self.reads = []

    def __getitem__(self, item):
        key, time_selection, gids = item
        self.reads.append((key, time_selection, tuple(int(gid) for gid in gids)))
        return self.datasets[key][time_selection, :][:, list(gids)]

    def close(self):
        pass


def test_county_weather_nsrdb_reads_only_top_of_hour_rows(tmp_path, monkeypatch):
    centroids = tmp_path / "inputs" / "county_centroids" / "county_population_centroids_regridded.csv"
    centroids.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "county_FIPS": ["01001", "01003"],
            "nsrdb_gid": [0, 1],
            "county_pop_lat": [32.5, 30.6],
            "county_pop_lon": [-86.6, -87.7],
        }
    ).to_csv(centroids, index=False)
    config = normalize_config(
        {
            "region_code": "COUNTY",
            "target_years": [2022],
            "local_data_root": str(tmp_path / "local"),
            "inputs_root": str(tmp_path / "inputs"),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "weather": {"county_centroids_csv": str(centroids), "overwrite": True},
        },
        base_dir=tmp_path,
    )
    selection = selections_for_year(config.source_windows, 2022)[0]
    fake = _FakeHsdsResource(
        pd.date_range("2022-01-01T00:00:00Z", periods=4, freq="30min"),
        {"ghi": np.arange(8, dtype=float).reshape(4, 2)},
    )
    monkeypatch.setattr("wxdata.county_weather._open_resource", lambda *_args, **_kwargs: fake)

    row = download_county_weather_h5(config, selection=selection, source="nsrdb", hsds_profile="private")

    assert row["rows_written"] == 2
    with h5py.File(row["output_h5"], "r") as h5_file:
        assert h5_file["ghi"].shape == (2, 2)
        assert h5_file["time_utc"][:].astype(str).tolist() == [
            "2022-01-01T00:00:00Z",
            "2022-01-01T01:00:00Z",
        ]
        assert np.array_equal(h5_file["ghi"][:], np.asarray([[0.0, 1.0], [4.0, 5.0]], dtype=np.float32))
    assert all(read[1] == slice(0, 3, 2) for read in fake.reads)


def test_site_weather_nsrdb_reads_only_top_of_hour_rows(tmp_path, monkeypatch):
    config = _stage_config(tmp_path)
    selection = selections_for_year(config.source_windows, 2022)[0]
    mapping_path = regridded_mapping_path(config, "nsrdb", selection, kind="solar")
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "nsrdb_gid": [0, 1],
            "nsrdb_nameplate": [10.0, 20.0],
            "nsrdb_lat": [35.0, 36.0],
            "nsrdb_lon": [-100.0, -101.0],
            "nsrdb_timezone": [-6, -6],
            "nsrdb_elevation": [300.0, 400.0],
        }
    ).to_csv(mapping_path, index=False)
    site_map = tmp_path / "inputs" / "miso_subregions" / "eia860_2024_operable_miso_subregions.xlsx"
    site_map.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "generator_set": ["eia860_2024_operable", "eia860_2024_operable"],
            "source_key": ["nsrdb", "nsrdb"],
            "gid": [0, 1],
            "lat": [35.0, 36.0],
            "lon": [-100.0, -101.0],
            "miso_lrz": ["LRZ1", "LRZ4"],
            "ba_code": ["MISO_0001", "MISO_0004"],
            "ba_number": ["0001", "0004"],
            "assignment_method": ["test", "test"],
            "notes": ["", ""],
        }
    ).to_excel(site_map, sheet_name="mapping", index=False)
    datasets = {
        variable: np.arange(8, dtype=float).reshape(4, 2) + offset
        for offset, variable in enumerate(("dni", "dhi", "ghi", "air_temperature", "wind_speed"))
    }
    fake = _FakeHsdsResource(pd.date_range("2022-01-01T00:00:00Z", periods=4, freq="30min"), datasets)
    monkeypatch.setattr("wxdata.site_weather._open_resource", lambda *_args, **_kwargs: fake)

    row = download_site_weather_h5(
        config,
        selection=selection,
        kind="solar",
        source="nsrdb",
        hsds_profile="private",
    )

    assert row["rows_written"] == 2
    with h5py.File(row["output_h5"], "r") as h5_file:
        assert h5_file["ghi"].shape == (2, 2)
        assert h5_file["time_utc"][:].astype(str).tolist() == [
            "2022-01-01T00:00:00Z",
            "2022-01-01T01:00:00Z",
        ]
        assert np.array_equal(h5_file["ghi"][:], np.asarray([[2.0, 3.0], [6.0, 7.0]], dtype=np.float32))
    assert all(read[1] == slice(0, 3, 2) for read in fake.reads)


def _stage_config(tmp_path):
    return normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "inputs_root": str(tmp_path / "inputs"),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {"mode": "actual_passthrough", "use_ba_weather": False},
        },
        base_dir=tmp_path,
    )


def _write_cf_h5(path, *, cf_name, values, nameplate, ba_code=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as h5_file:
        h5_file.create_dataset("time_utc", data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"])
        h5_file.create_dataset("gids", data=[1, 2])
        h5_file.create_dataset("nameplate_mw", data=nameplate)
        if ba_code is not None:
            h5_file.create_dataset("ba_code", data=ba_code, dtype=h5py.string_dtype("utf-8"))
        h5_file.create_dataset(cf_name, data=values)


def test_renewables_forecast_aggregates_cf_h5_inputs(tmp_path):
    config = _stage_config(tmp_path)
    selection = selections_for_year(config.source_windows, 2022)[0]
    _write_cf_h5(
        site_cf_h5_path(config, selection, kind="wind", source="bchrrr"),
        cf_name="wind_cf",
        values=[[0.2, 0.4], [0.6, 0.8]],
        nameplate=[10, 30],
    )
    _write_cf_h5(
        site_cf_h5_path(config, selection, kind="solar", source="nsrdb"),
        cf_name="solar_cf",
        values=[[0.5, 0.25], [0.1, 0.2]],
        nameplate=[20, 20],
    )

    rows = compute_weighted_cf_for_selection(config, selection)
    wind_row = next(row for row in rows if row["technology"] == "wind")
    solar_row = next(row for row in rows if row["technology"] == "solar")
    wind_frame = pd.read_csv(wind_row["output_csv"])
    solar_frame = pd.read_csv(solar_row["output_csv"])

    assert {row["status"] for row in rows} == {"ok"}
    assert list(wind_frame.columns) == ["time_utc", "wind_cf"]
    assert list(solar_frame.columns) == ["time_utc", "solar_cf"]
    assert np.isclose(wind_frame.loc[0, "wind_cf"], 0.35)
    assert np.isclose(solar_frame.loc[0, "solar_cf"], 0.375)


def test_weighted_cf_writes_zero_for_empty_site_cf(tmp_path):
    config = _stage_config(tmp_path)
    selection = selections_for_year(config.source_windows, 2022)[0]
    cf_path = site_cf_h5_path(config, selection, kind="wind", source="bchrrr")
    cf_path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(cf_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=np.array([], dtype=np.int64))
        h5_file.create_dataset("nameplate_mw", data=np.array([], dtype=float))
        h5_file.create_dataset("wind_cf", shape=(2, 0), dtype="f4")

    row = compute_weighted_cf_for_kind(config, selection, kind="wind")
    frame = pd.read_csv(row["output_csv"])

    assert row["status"] == "ok"
    assert list(frame["wind_cf"]) == [0.0, 0.0]


def test_weighted_cf_subregion_uses_total_miso_site_cf_h5_and_workbook(tmp_path):
    config = _stage_config(tmp_path)
    selection = selections_for_year(config.source_windows, 2022)[0]
    total_cf_h5 = site_cf_h5_path(config, selection, kind="wind", source="bchrrr")
    _write_cf_h5(
        total_cf_h5,
        cf_name="wind_cf",
        values=[[0.2, 0.9], [0.4, 0.1]],
        nameplate=[10, 30],
    )
    site_map = tmp_path / "inputs" / "miso_subregions" / "eia860_2024_operable_miso_subregions.xlsx"
    site_map.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "generator_set": ["eia860_2024_operable", "eia860_2024_operable"],
            "source_key": ["bchrrr", "bchrrr"],
            "gid": [1, 2],
            "lat": [46.0, 45.5],
            "lon": [-104.0, -103.5],
            "miso_lrz": ["LRZ1", "LRZ4"],
            "ba_code": ["MISO_0001", "MISO_0004"],
            "ba_number": ["0001", "0004"],
            "assignment_method": ["test", "test"],
            "notes": ["", ""],
        }
    ).to_excel(site_map, sheet_name="mapping", index=False)
    subregion = miso_renewable_subregion_config(
        config,
        {"ba_code": "MISO_0001", "miso_lrz": ("LRZ1",)},
    )

    row = compute_weighted_cf_for_kind(subregion, selection, kind="wind")
    frame = pd.read_csv(row["output_csv"])

    assert row["status"] == "ok"
    assert row["input_h5"] == str(total_cf_h5)
    assert "MISO_0001_wind_bchrrr_2022.csv" in row["output_csv"]
    assert list(frame["wind_cf"]) == [0.2, 0.4]


def test_read_regridded_mapping_applies_miso_site_map(tmp_path):
    config = _stage_config(tmp_path)
    mapping_path = regridded_mapping_path(config, "bchrrr")
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "bchrrr_gid": [101, 202],
            "nameplate_mw": [10.0, 20.0],
        }
    ).to_csv(mapping_path, index=False)
    site_map = tmp_path / "inputs" / "miso_subregions" / "eia860_2024_operable_miso_subregions.xlsx"
    site_map.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "generator_set": ["eia860_2024_operable", "eia860_2024_operable"],
            "source_key": ["bchrrr", "bchrrr"],
            "gid": [101, 202],
            "lat": [46.0, 45.5],
            "lon": [-104.0, -103.5],
            "miso_lrz": ["LRZ1", "LRZ4"],
            "ba_code": ["MISO_0001", "MISO_0004"],
            "ba_number": ["0001", "0004"],
            "assignment_method": ["test", "test"],
            "notes": ["", ""],
        }
    ).to_excel(site_map, sheet_name="mapping", index=False)

    mapping = read_regridded_mapping(config, "bchrrr")

    assert list(mapping.frame["miso_lrz"]) == ["LRZ1", "LRZ4"]
    assert list(mapping.frame["ba_code"]) == ["MISO_0001", "MISO_0004"]
    assert list(mapping.frame["ba_number"]) == ["0001", "0004"]


def test_read_miso_site_map_rejects_old_subregion_column(tmp_path):
    site_map = tmp_path / "miso_map.xlsx"
    pd.DataFrame(
        {
            "generator_set": ["eia860_2024_operable"],
            "source_key": ["bchrrr"],
            "gid": [101],
            "lat": [46.0],
            "lon": [-104.0],
            "miso_lrz": ["LRZ1"],
            "miso_subregion": ["MISO_0001"],
            "assignment_method": ["test"],
            "notes": [""],
        }
    ).to_excel(site_map, sheet_name="mapping", index=False)

    with pytest.raises(ValueError, match="ba_code"):
        read_miso_site_map(site_map)


def test_site_cf_h5_preserves_miso_lrz_metadata(tmp_path):
    weather_path = tmp_path / "MISO_0001_wind_2022.h5"
    cf_path = tmp_path / "MISO_0001_wind_2022_cf.h5"
    with h5py.File(weather_path, "w") as h5_file:
        h5_file.create_dataset("time_utc", data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"])
        h5_file.create_dataset("gids", data=[1, 2])
        h5_file.create_dataset("nameplate_mw", data=[10.0, 20.0])
        h5_file.create_dataset("ba_code", data=["MISO_0001", "MISO_0001"])
        h5_file.create_dataset("miso_lrz", data=["LRZ1", "LRZ1"])
        h5_file.create_dataset("wind_cf", data=[[0.2, 0.4], [0.6, 0.8]])

    write_site_cf_h5(
        weather_path,
        cf_path,
        kind="wind",
        dataset_name="wind_cf",
        sam_inputs=None,
    )

    with h5py.File(cf_path, "r") as h5_file:
        assert "wind_cf" in h5_file
        assert "ba_code" in h5_file
        assert "miso_lrz" in h5_file


def test_site_cf_h5_filters_legacy_solar_weather_to_top_of_hour(tmp_path):
    weather_path = tmp_path / "MISO_solar_2022.h5"
    cf_path = tmp_path / "MISO_solar_2022_cf.h5"
    with h5py.File(weather_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=[
                "2022-01-01T00:00:00Z",
                "2022-01-01T00:30:00Z",
                "2022-01-01T01:00:00Z",
            ],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=[1, 2])
        h5_file.create_dataset("nameplate_mw", data=[10.0, 20.0])
        h5_file.create_dataset("solar_cf", data=[[0.1, 0.2], [0.9, 0.9], [0.3, 0.4]])

    write_site_cf_h5(
        weather_path,
        cf_path,
        kind="solar",
        dataset_name="solar_cf",
        sam_inputs=None,
    )

    with h5py.File(cf_path, "r") as h5_file:
        assert h5_file["solar_cf"].shape == (2, 2)
        assert list(h5_file["time_utc"].asstr()[:]) == ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"]
        assert np.allclose(h5_file["solar_cf"][:], [[0.1, 0.2], [0.3, 0.4]])


def test_site_cf_h5_drops_feb29_for_wind_and_solar_copy_paths(tmp_path):
    times = [
        "2020-02-28T23:00:00Z",
        "2020-02-29T00:00:00Z",
        "2020-02-29T01:00:00Z",
        "2020-03-01T00:00:00Z",
    ]
    for kind in ("wind", "solar"):
        weather_path = tmp_path / f"MISO_{kind}_2020.h5"
        cf_path = tmp_path / f"MISO_{kind}_2020_cf.h5"
        with h5py.File(weather_path, "w") as h5_file:
            h5_file.create_dataset("time_utc", data=times, dtype=h5py.string_dtype("utf-8"))
            h5_file.create_dataset("gids", data=[1])
            h5_file.create_dataset("nameplate_mw", data=[1.0])
            h5_file.create_dataset(f"{kind}_cf", data=np.arange(4, dtype=np.float32).reshape(4, 1))

        write_site_cf_h5(
            weather_path,
            cf_path,
            kind=kind,
            dataset_name=f"{kind}_cf",
            sam_inputs=None,
        )

        with h5py.File(cf_path, "r") as h5_file:
            assert list(h5_file["time_utc"].asstr()[:]) == [
                "2020-02-28T23:00:00Z",
                "2020-03-01T00:00:00Z",
            ]
            assert np.allclose(h5_file[f"{kind}_cf"][:, 0], [0.0, 3.0])


def test_complete_site_cf_h5_rejects_stale_feb29_outputs(tmp_path):
    cf_path = tmp_path / "stale_site_cf.h5"
    with h5py.File(cf_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2020-02-29T00:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=[1])
        h5_file.create_dataset("nameplate_mw", data=[1.0])
        h5_file.create_dataset("wind_cf", data=[[0.5]])

    assert not _complete_site_cf_h5(cf_path, "wind_cf")


def test_complete_site_cf_h5_rejects_weather_metadata_mismatch(tmp_path):
    weather_path = tmp_path / "weather.h5"
    with h5py.File(weather_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=[2])
        h5_file.create_dataset("nameplate_mw", data=[10.0])
        h5_file.create_dataset("latitude", data=[41.0])
        h5_file.create_dataset("longitude", data=[-93.0])

    cf_path = tmp_path / "site_cf.h5"
    with h5py.File(cf_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=[1])
        h5_file.create_dataset("nameplate_mw", data=[10.0])
        h5_file.create_dataset("latitude", data=[41.0])
        h5_file.create_dataset("longitude", data=[-93.0])
        h5_file.create_dataset("wind_cf", data=[[0.5]])

    assert not _complete_site_cf_h5(cf_path, "wind_cf", weather_path=weather_path)


def test_site_cf_h5_handles_empty_site_weather(tmp_path):
    weather_path = tmp_path / "MISO_8910_wind_2022.h5"
    cf_path = tmp_path / "MISO_8910_wind_2022_cf.h5"
    with h5py.File(weather_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=np.array([], dtype=np.int64))
        h5_file.create_dataset("nameplate_mw", data=np.array([], dtype=float))

    write_site_cf_h5(
        weather_path,
        cf_path,
        kind="wind",
        dataset_name="wind_cf",
        sam_inputs=None,
    )

    with h5py.File(cf_path, "r") as h5_file:
        assert h5_file["wind_cf"].shape == (2, 0)
        assert h5_file["gids"].shape == (0,)


def test_site_weather_h5_metadata_includes_miso_lrz(tmp_path):
    frame = pd.DataFrame(
        {
            "ba_code": ["MISO_0001"],
            "ba_number": ["0001"],
            "miso_lrz": ["LRZ1"],
            "county_fips": ["01001"],
        }
    )
    mapping = RegriddedMapping(
        path=tmp_path / "mapping.csv",
        gids=np.array([1]),
        nameplate_mw=np.array([10.0]),
        frame=frame,
    )
    path = tmp_path / "site_weather.h5"
    with h5py.File(path, "w") as h5_file:
        _write_mapping_meta_datasets(h5_file, mapping)

    with h5py.File(path, "r") as h5_file:
        assert "ba_code" in h5_file
        assert "county_fips" in h5_file
        assert "miso_lrz" in h5_file


def test_site_weather_meta_prefers_regridded_csv_columns(tmp_path):
    mapping = RegriddedMapping(
        path=tmp_path / "SWPP_bchrrr.csv",
        gids=np.array([101, 202]),
        nameplate_mw=np.array([10.0, 20.0]),
        frame=pd.DataFrame(
            {
                "bchrrr_gid": [101, 202],
                "bchrrr_lat": [35.1, 36.2],
                "bchrrr_lon": [-97.1, -98.2],
                "bchrrr_elevation": [300.0, 400.0],
                "bchrrr_timezone": [-6, -6],
            }
        ),
    )

    class FailingHandler:
        def __getitem__(self, _key):
            raise AssertionError("HSDS meta should not be read when mapping metadata is complete.")

    meta = _read_meta(
        load_config("configs/ba/swpp_pilot.yaml"),
        {"handler": FailingHandler()},
        mapping,
        source="bchrrr",
    )

    assert list(meta["latitude"]) == [35.1, 36.2]
    assert list(meta["longitude"]) == [-97.1, -98.2]
    assert list(meta["elevation"]) == [300.0, 400.0]
    assert list(meta["timezone"]) == [-6, -6]


def test_renewables_keep_top_of_hour_cf_rows():
    frame = _cf_frame(
        [
            "2022-01-01T00:00:00Z",
            "2022-01-01T00:30:00Z",
            "2022-01-01T01:00:00Z",
            "2022-01-01T01:30:00Z",
        ],
        np.array([0.1, 0.3, 0.5, 0.7]),
        "solar_cf",
    )

    assert list(frame["time_utc"]) == ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"]
    assert list(frame["solar_cf"]) == [0.1, 0.5]


def test_weighted_cf_matches_when_nsrdb_site_cf_is_already_hourly(tmp_path):
    full_path = tmp_path / "full_subhourly_site_cf.h5"
    hourly_path = tmp_path / "hourly_site_cf.h5"
    nameplate = np.array([10.0, 30.0])
    full_cf = np.asarray(
        [
            [0.20, 0.40],
            [0.90, 0.90],
            [0.60, 0.80],
            [0.10, 0.10],
        ],
        dtype=np.float32,
    )
    hourly_cf = full_cf[[0, 2], :]
    for path, times, values in (
        (
            full_path,
            [
                "2022-01-01T00:00:00Z",
                "2022-01-01T00:30:00Z",
                "2022-01-01T01:00:00Z",
                "2022-01-01T01:30:00Z",
            ],
            full_cf,
        ),
        (
            hourly_path,
            ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            hourly_cf,
        ),
    ):
        with h5py.File(path, "w") as h5_file:
            h5_file.create_dataset("time_utc", data=times, dtype=h5py.string_dtype("utf-8"))
            h5_file.create_dataset("gids", data=[1, 2])
            h5_file.create_dataset("nameplate_mw", data=nameplate)
            h5_file.create_dataset("solar_cf", data=values)

    full_frame = weighted_cf_frame(full_path, kind="solar")
    hourly_frame = weighted_cf_frame(hourly_path, kind="solar")

    pd.testing.assert_frame_equal(
        full_frame.reset_index(drop=True),
        hourly_frame.reset_index(drop=True),
    )


def test_weighted_cf_aligns_drop_leap_profile_to_no_leap_timestamps(tmp_path):
    path = tmp_path / "site_cf.h5"
    full_time = pd.date_range("2020-01-01", "2021-01-01", freq="h", inclusive="left", tz="UTC")
    no_leap_hours = len(full_time) - 24
    with h5py.File(path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=full_time.strftime("%Y-%m-%dT%H:%M:%SZ").to_numpy(),
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("gids", data=[1])
        h5_file.create_dataset("nameplate_mw", data=[1.0])
        h5_file.create_dataset("solar_cf", data=np.ones((no_leap_hours, 1), dtype=np.float32))

    frame = weighted_cf_frame(path, kind="solar")

    assert len(frame) == 8760
    assert not frame["time_utc"].str.startswith("2020-02-29").any()
    assert "2020-12-31T23:00:00Z" in set(frame["time_utc"])


def test_load_forecast_actual_passthrough_mode(tmp_path):
    config = _stage_config(tmp_path)
    selection = selections_for_year(config.source_windows, 2022)[0]
    path = actuals_output_path(config, "load", 2022)
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z"],
            "load_actual_mw": [1234.5],
        }
    ).to_csv(path, index=False)

    output = forecast_load_selection(config, selection)
    frame = pd.read_csv(output)

    assert list(frame.columns) == ["time_utc", "load_mw"]
    assert frame.loc[0, "load_mw"] == 1234.5


def test_load_forecast_writes_direct_miso_and_subregion_outputs(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {
                "mode": "actual_passthrough",
                "ba_code": "MISO",
                "tell_region": "56669",
                "ba_weather_code": "MISO",
                "miso_subregions": True,
            },
        },
        base_dir=tmp_path,
    )
    direct_total_path = config.paths["actuals"] / "eia930" / "MISO_load_2022.csv"
    direct_total_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            "load_actual_mw": [999.0, 1001.0],
        }
    ).to_csv(direct_total_path, index=False)

    subregion_loads = {
        "MISO_0001": [100.0, 110.0],
        "MISO_0004": [10.0, 20.0],
        "MISO_0006": [30.0, 40.0],
        "MISO_0027": [50.0, 60.0],
        "MISO_0035": [70.0, 80.0],
        "MISO_8910": [90.0, 100.0],
    }
    for region_code, loads in subregion_loads.items():
        path = config.paths["actuals"] / "eia930" / f"{region_code}_load_2022.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            {
                "time_utc": ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
                "load_actual_mw": loads,
            }
        ).to_csv(path, index=False)

    forecast_load(config)
    selection = selections_for_year(config.source_windows, 2022)[0]
    frame = pd.read_csv(load_output_path(config, selection))

    assert list(frame["time_utc"]) == ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"]
    assert list(frame["load_mw"]) == [999.0, 1001.0]
    child_config = miso_subregion_config(config, miso_subregion_load_components(config)[0])
    child_frame = pd.read_csv(load_output_path(child_config, selection))
    assert list(child_frame["load_mw"]) == [100.0, 110.0]


def test_load_weather_forcing_uses_humidity_when_reading_h5(tmp_path):
    config = _stage_config(tmp_path)
    selection = selections_for_year(config.source_windows, 2022)[0]
    mapping_path = config.paths["inputs_root"] / "county_mapping" / "ba_service_territory_2019.csv"
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "County_FIPS": ["00001", "00003"],
            "Year": [2019, 2019],
            "BA_Number": ["1", "1"],
            "BA_Code": ["MISO", "MISO"],
        }
    ).to_csv(
        mapping_path,
        index=False,
    )
    bchrrr_path = county_weather_h5_path(config, source="bchrrr", year=2022)
    nsrdb_path = county_weather_h5_path(config, source="nsrdb", year=2022)
    bchrrr_path.parent.mkdir(parents=True, exist_ok=True)
    nsrdb_path.parent.mkdir(parents=True, exist_ok=True)

    with h5py.File(bchrrr_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("county_fips", data=["00001", "00003"], dtype=h5py.string_dtype("utf-8"))
        h5_file.create_dataset("gids", data=[1, 3])
        h5_file.create_dataset("temperature_2m", data=[[10, 20], [11, 21]])
        h5_file.create_dataset("specifichumidity_2m", data=[[0.004, 0.008], [0.005, 0.009]])
        h5_file.create_dataset("windspeed_10m", data=[[5, 7], [6, 8]])
        h5_file.create_dataset("relativehumidity_2m", data=[[40.0, 60.0], [45.0, 65.0]])
        h5_file.create_dataset("pressure_0m", data=[[1010.0, 1020.0], [1011.0, 1021.0]])

    with h5py.File(nsrdb_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=[
                "2022-01-01T00:00:00Z",
                "2022-01-01T00:30:00Z",
                "2022-01-01T01:00:00Z",
            ],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("county_fips", data=["00001", "00003"], dtype=h5py.string_dtype("utf-8"))
        h5_file.create_dataset("gids", data=[1, 3])
        h5_file.create_dataset("ghi", data=[[100, 300], [999, 999], [200, 400]])

    row = write_load_weather_forcing(config, selection)
    frame = pd.read_csv(row["output_csv"])

    assert row["status"] == "ok"
    assert list(frame.columns) == [
        "time_utc",
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
    ]
    assert list(frame["ghi"]) == [200.0, 300.0]
    assert np.allclose(frame["specifichumidity_2m"], [0.006, 0.007])
    assert np.allclose(frame["relativehumidity_2m"], [50.0, 55.0])
    assert np.allclose(frame["pressure_0m"], [101500.0, 101600.0])


def test_load_weather_forcing_derives_q_from_raw_wtk_h5(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "inputs_root": str(tmp_path / "inputs"),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "wtk",
                        "solar_source": "nsrdb",
                        "load_weather_source": "wtk_nsrdb",
                    }
                ]
            },
            "load": {"mode": "actual_passthrough", "use_ba_weather": False},
        },
        base_dir=tmp_path,
    )
    selection = selections_for_year(config.source_windows, 2022)[0]
    mapping_path = config.paths["inputs_root"] / "county_mapping" / "ba_service_territory_2019.csv"
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "County_FIPS": ["00001", "00003"],
            "BA_Code": ["MISO", "MISO"],
        }
    ).to_csv(mapping_path, index=False)

    wtk_path = county_weather_h5_path(config, source="wtk", year=2022)
    nsrdb_path = county_weather_h5_path(config, source="nsrdb", year=2022)
    wtk_path.parent.mkdir(parents=True, exist_ok=True)
    nsrdb_path.parent.mkdir(parents=True, exist_ok=True)

    with h5py.File(wtk_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("county_fips", data=["00001", "00003"], dtype=h5py.string_dtype("utf-8"))
        h5_file.create_dataset("gids", data=[1, 3])
        h5_file.create_dataset("temperature_2m", data=[[283.15, 293.15], [284.15, 294.15]])
        h5_file.create_dataset("relativehumidity_2m", data=[[50.0, 50.0], [50.0, 50.0]])
        h5_file.create_dataset("pressure_0m", data=[[101325.0, 101325.0], [101325.0, 101325.0]])
        h5_file.create_dataset("windspeed_10m", data=[[5.0, 7.0], [6.0, 8.0]])

    with h5py.File(nsrdb_path, "w") as h5_file:
        h5_file.create_dataset(
            "time_utc",
            data=["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            dtype=h5py.string_dtype("utf-8"),
        )
        h5_file.create_dataset("county_fips", data=["00001", "00003"], dtype=h5py.string_dtype("utf-8"))
        h5_file.create_dataset("gids", data=[1, 3])
        h5_file.create_dataset("ghi", data=[[100.0, 300.0], [200.0, 400.0]])

    row = write_load_weather_forcing(config, selection)
    frame = pd.read_csv(row["output_csv"])

    def expected_q(temp_c_values):
        temp_c = np.asarray(temp_c_values, dtype=float)
        es = 6.112 * np.exp((17.67 * temp_c) / (temp_c + 243.5))
        vapor = 0.5 * es
        return np.mean((0.622 * vapor) / (1013.25 - 0.378 * vapor))

    assert row["status"] == "ok"
    assert np.allclose(frame["temperature_2m"], [15.0, 16.0])
    assert np.allclose(frame["windspeed_10m"], [6.0, 7.0])
    assert np.allclose(frame["ghi"], [200.0, 300.0])
    assert np.allclose(frame["relativehumidity_2m"], [50.0, 50.0])
    assert np.allclose(frame["pressure_0m"], [101325.0, 101325.0])
    assert np.allclose(
        frame["specifichumidity_2m"],
        [expected_q([10.0, 20.0]), expected_q([11.0, 21.0])],
    )


def test_tell_frame_adds_configured_engineered_features(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
            "load": {
                "mode": "tell",
                "tell_training_years": [2022],
                "engineered_features": "high",
                "population": 1,
            },
        },
        base_dir=tmp_path,
    )
    selection = selections_for_year(config.source_windows, 2022)[0]
    actual_path = actuals_output_path(config, "load", 2022)
    actual_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            "load_actual_mw": [1000.0, 1005.0],
        }
    ).to_csv(actual_path, index=False)
    weather_path = load_weather_path(config, selection)
    weather_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z", "2022-01-01T01:00:00Z"],
            "temperature_2m": [10.0, 11.0],
            "specifichumidity_2m": [None, None],
            "windspeed_10m": [5.0, 6.0],
            "ghi": [0.0, 0.0],
            "relativehumidity_2m": [50.0, 55.0],
            "pressure_0m": [101325.0, 101325.0],
        }
    ).to_csv(weather_path, index=False)

    frame = _tell_frame(config, selection, 2022)

    assert "temperature_2m_x_specifichumidity_2m" in tell_x_variables(config)
    assert "temperature_2m_x_specifichumidity_2m" in frame.columns
    assert frame["specifichumidity_2m"].isna().sum() == 2
    assert frame["temperature_2m_x_specifichumidity_2m"].isna().sum() == 2
    assert frame.loc[0, "Hour"] == 18


def _write_tell_weather_csv(config, selection, rows):
    path = load_weather_path(config, selection)
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False)


def _tell_weather_rows(times, temperatures):
    return {
        "time_utc": times,
        "temperature_2m": temperatures,
        "specifichumidity_2m": [0.004] * len(times),
        "windspeed_10m": [5.0] * len(times),
        "ghi": [0.0] * len(times),
        "relativehumidity_2m": [50.0] * len(times),
        "pressure_0m": [101325.0] * len(times),
    }


def test_tell_prediction_warm_start_respects_same_load_weather_context(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2014, 2015, 2016],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2014],
                        "wind_source": "wtk",
                        "solar_source": "nsrdb",
                        "load_weather_source": "wtk_nsrdb",
                    },
                    {
                        "years": [2015, 2016],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    },
                ]
            },
            "load": {
                "mode": "tell",
                "engineered_features": "high",
                "population": 1,
            },
        },
        base_dir=tmp_path,
    )
    selections = {
        selection.year: selection
        for year in (2014, 2015, 2016)
        for selection in selections_for_year(config.source_windows, year)
    }
    _write_tell_weather_csv(
        config,
        selections[2014],
        _tell_weather_rows(
            ["2014-12-31T22:00:00Z", "2014-12-31T23:00:00Z"],
            [1.0, 2.0],
        ),
    )
    _write_tell_weather_csv(
        config,
        selections[2015],
        _tell_weather_rows(
            ["2015-12-31T22:00:00Z", "2015-12-31T23:00:00Z"],
            [10.0, 20.0],
        ),
    )
    _write_tell_weather_csv(
        config,
        selections[2016],
        _tell_weather_rows(
            ["2016-01-01T00:00:00Z", "2016-01-01T01:00:00Z"],
            [100.0, 120.0],
        ),
    )

    frame_2015 = _tell_prediction_frame(config, selections[2015], 2015)
    frame_2016 = _tell_prediction_frame(config, selections[2016], 2016)

    assert frame_2015["year"].eq(2015).all()
    assert frame_2015.loc[0, "temperature_2m_roll_mean_24h"] == 10.0
    assert frame_2016["year"].eq(2016).all()
    assert np.isclose(frame_2016.loc[0, "temperature_2m_roll_mean_24h"], (10.0 + 20.0 + 100.0) / 3.0)


def test_tell_training_warm_start_keeps_context_out_of_training_rows(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2015, 2016],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2015, 2016],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    },
                ]
            },
            "load": {
                "mode": "tell",
                "tell_training_years": [2016],
                "engineered_features": "high",
                "population": 1,
            },
        },
        base_dir=tmp_path,
    )
    selection_2015 = selections_for_year(config.source_windows, 2015)[0]
    selection_2016 = selections_for_year(config.source_windows, 2016)[0]
    _write_tell_weather_csv(
        config,
        selection_2015,
        _tell_weather_rows(
            ["2015-12-31T22:00:00Z", "2015-12-31T23:00:00Z"],
            [10.0, 20.0],
        ),
    )
    _write_tell_weather_csv(
        config,
        selection_2016,
        _tell_weather_rows(
            ["2016-01-01T00:00:00Z", "2016-01-01T01:00:00Z"],
            [100.0, 120.0],
        ),
    )
    actual_path = actuals_output_path(config, "load", 2016)
    actual_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "time_utc": ["2016-01-01T00:00:00Z", "2016-01-01T01:00:00Z"],
            "load_actual_mw": [1000.0, 1005.0],
        }
    ).to_csv(actual_path, index=False)

    frame = _tell_training_frame(config, selection_2016, [2016])

    assert frame["year"].eq(2016).all()
    assert np.isclose(frame.loc[0, "temperature_2m_roll_mean_24h"], (10.0 + 20.0 + 100.0) / 3.0)


def test_load_weather_warm_start_requires_matching_climate_context(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2040, 2041, 2042],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "future": [
                    {
                        "years": [2040],
                        "wind_source": "sup3rcc",
                        "solar_source": "sup3rcc",
                        "load_weather_source": "sup3rcc",
                        "scenario": "ssp585",
                        "climate_model": "model_a",
                        "source_label": "ssp585_a",
                    },
                    {
                        "years": [2041, 2042],
                        "wind_source": "sup3rcc",
                        "solar_source": "sup3rcc",
                        "load_weather_source": "sup3rcc",
                        "scenario": "ssp585",
                        "climate_model": "model_b",
                        "source_label": "ssp585_b",
                    },
                ]
            },
        },
        base_dir=tmp_path,
    )
    selection_2041 = selections_for_year(config.source_windows, 2041)[0]
    selection_2042 = selections_for_year(config.source_windows, 2042)[0]

    assert _previous_load_weather_context(config, selection_2041, 2041) is None
    assert _previous_load_weather_context(config, selection_2042, 2042).year == 2041


def test_read_weather_for_year_requires_native_ba_weather_schema(tmp_path):
    config = normalize_config(
        {
            "region_code": "MISO",
            "geography_type": "ba",
            "target_years": [2022],
            "local_data_root": str(tmp_path),
            "forecast_cases": {
                "historical_reference": [
                    {
                        "years": [2022],
                        "wind_source": "bchrrr",
                        "solar_source": "nsrdb",
                        "load_weather_source": "bchrrr_nsrdb",
                    }
                ]
            },
        },
        base_dir=tmp_path,
    )
    selection = selections_for_year(config.source_windows, 2022)[0]
    weather_path = load_weather_path(config, selection)
    weather_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z"],
            "temperature_2m": [10.0],
            "specifichumidity_2m": [0.004],
            "windspeed_10m": [5.0],
            "ghi": [0.0],
            "relativehumidity_2m": [50.0],
            "pressure_0m": [101325.0],
        }
    ).to_csv(weather_path, index=False)

    frame = _read_weather_for_year(config, selection, 2022)
    assert list(frame.columns) == [
        "time_utc",
        "temperature_2m",
        "specifichumidity_2m",
        "windspeed_10m",
        "ghi",
        "relativehumidity_2m",
        "pressure_0m",
    ]

    pd.DataFrame(
        {
            "time_utc": ["2022-01-01T00:00:00Z"],
            "temp": [10.0],
            "q": [0.004],
            "wind": [5.0],
            "ghi": [0.0],
        }
    ).to_csv(weather_path, index=False)

    with pytest.raises(ValueError, match="missing required columns"):
        _read_weather_for_year(config, selection, 2022)


def test_effective_tell_x_variables_drop_constants():
    frame = pd.DataFrame(
        {
            "temperature_2m": [10.0, 11.0, 12.0],
            "specifichumidity_2m": [0.0, 0.0, 0.0],
            "Population": [1.0, 1.0, 1.0],
            "Hour": [0, 1, 2],
        }
    )

    assert _effective_x_variables(
        frame,
        ["temperature_2m", "specifichumidity_2m", "Population", "Hour"],
    ) == [
        "temperature_2m",
        "Hour",
    ]


def test_rolling_mlp_windows_match_legacy_load_script_shape():
    config = load_config("configs/ba/miso_pilot.yaml")
    settings = config.settings["load"]
    frame = pd.DataFrame(
        {
            "Time_UTC": pd.date_range(
                "2019-01-01 00:00:00",
                "2022-12-31 23:00:00",
                freq="h",
            )
        }
    )

    windows = _rolling_validation_windows(frame, settings)

    assert len(windows) == 4
    assert all(window["train_start"] == pd.Timestamp("2019-01-01 00:00:00", tz="UTC") for window in windows)
    assert windows[-1]["end_ts"] == pd.Timestamp("2022-12-31 23:00:00", tz="UTC")
    assert windows[-1]["split_ts"] == pd.Timestamp("2022-12-01 23:00:00", tz="UTC")


def test_miso_runtime_subregions_use_reviewed_workbook():
    config = load_config("configs/ba/miso_pilot.yaml")
    path = miso_site_map_path(config)

    assert path.parent.name == "miso_subregions"
    assert path.name == "eia860_2024_operable_miso_subregions.xlsx"


def test_publication_verification_metric_helpers():
    actual = pd.Series([10.0, 20.0, 30.0])
    modeled = pd.Series([12.0, 18.0, 33.0])

    renewable = compute_renewable_metrics(actual, modeled)
    load = compute_load_metrics(actual, modeled)

    assert renewable["n_obs"] == 3
    assert load["n_obs"] == 3
    assert np.isclose(renewable["MBE_MW"], 1.0)
    assert np.isclose(renewable["RMSE_MW"], np.sqrt((4.0 + 4.0 + 9.0) / 3.0))
    assert np.isclose(load["RMS_ABS"], renewable["RMSE_MW"])
    assert np.isclose(load["RMS_NORM"], load["RMS_ABS"] / actual.mean())


def test_tell_model_selection_metric_requires_current_name():
    stale_metric = "RMS_" + "NOR"
    stats = pd.DataFrame([{stale_metric: 0.12}])

    assert np.isnan(_metric_value(stats, "RMS_NORM"))
