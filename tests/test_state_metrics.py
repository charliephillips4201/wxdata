from pathlib import Path

import numpy as np
import pandas as pd

from wxdata.state_metrics import (
    build_state_scenario_frame,
    load_state_metrics_config,
    planned_state_metric_builds,
    read_gcam_state_targets,
    state_cf_path,
    state_county_weights,
    state_load_path,
    state_scenario_metrics_path,
)


def test_state_county_weights_excludes_total_miso_and_keeps_subregions(tmp_path):
    mapping = tmp_path / "mapping.csv"
    population = tmp_path / "population.csv"
    pd.DataFrame(
        [
            {
                "Year": 2019,
                "State_FIPS": 19000,
                "State_Name": "Iowa",
                "County_FIPS": 19001,
                "County_Name": "Adair County",
                "BA_Number": 1,
                "BA_Code": "MISO",
            },
            {
                "Year": 2019,
                "State_FIPS": 19000,
                "State_Name": "Iowa",
                "County_FIPS": 19003,
                "County_Name": "Adams County",
                "BA_Number": 1,
                "BA_Code": "MISO_0001",
            },
            {
                "Year": 2019,
                "State_FIPS": 17000,
                "State_Name": "Illinois",
                "County_FIPS": 17001,
                "County_Name": "Adams County",
                "BA_Number": 1,
                "BA_Code": "MISO_0001",
            },
        ]
    ).to_csv(mapping, index=False)
    pd.DataFrame(
        [
            {"county_FIPS": 19001, "pop_2020": 10},
            {"county_FIPS": 19003, "pop_2020": 30},
            {"county_FIPS": 17001, "pop_2020": 70},
        ]
    ).to_csv(population, index=False)

    weights = state_county_weights(mapping, population, miso_subregions=("MISO_0001",))

    assert set(weights["ba_code"]) == {"MISO_0001"}
    assert np.isclose(weights["county_share_of_ba"].sum(), 1.0)
    assert weights.set_index("state_abbr").loc["IA", "county_share_of_ba"] == 0.3
    assert weights.set_index("state_abbr").loc["IA", "BA_Population_Fraction"] == 0.3


def test_state_county_weights_accepts_tell_shaped_static_population_and_excludes_nonload_bas(tmp_path):
    mapping = tmp_path / "mapping.csv"
    population = tmp_path / "population.csv"
    pd.DataFrame(
        [
            {
                "Year": 2019,
                "State_FIPS": 13000,
                "State_Name": "Georgia",
                "County_FIPS": 13007,
                "County_Name": "Baker County",
                "BA_Number": 1,
                "BA_Code": "SOCO",
            },
            {
                "Year": 2019,
                "State_FIPS": 13000,
                "State_Name": "Georgia",
                "County_FIPS": 13007,
                "County_Name": "Baker County",
                "BA_Number": 2,
                "BA_Code": "SEPA",
            },
            {
                "Year": 2019,
                "State_FIPS": 13000,
                "State_Name": "Georgia",
                "County_FIPS": 13009,
                "County_Name": "Baldwin County",
                "BA_Number": 1,
                "BA_Code": "SOCO",
            },
        ]
    ).to_csv(mapping, index=False)
    pd.DataFrame(
        [
            {"County_FIPS": 13007, "Year": 2020, "Population": 10},
            {"County_FIPS": 13009, "Year": 2020, "Population": 30},
            {"County_FIPS": 13007, "Year": 2030, "Population": 999},
            {"County_FIPS": 13009, "Year": 2030, "Population": 999},
        ]
    ).to_csv(population, index=False)

    weights = state_county_weights(mapping, population, miso_subregions=(), population_year=2020, excluded_load_bas=("SEPA",))

    assert set(weights["ba_code"]) == {"SOCO"}
    assert weights["Population"].sum() == 40
    assert np.isclose(weights["BA_Population_Fraction"].sum(), 1.0)
    assert weights.set_index("county_FIPS").loc[13007, "BA_Population_Fraction"] == 0.25


def test_read_gcam_state_targets_uses_filename_slug_and_interpolates(tmp_path):
    gcam = tmp_path / "electricity_demand_rcp45cooler_ssp3.csv"
    pd.DataFrame(
        [
            {
                "scenario": "ignored,date=2024",
                "region": "USA",
                "subRegion": "IA",
                "param": "elecFinalBySecTWh",
                "xLabel": "Year",
                "x": 2000,
                "vintage": "Vint_2000",
                "units": "Final Electricity by Sector (TWh)",
                "value": 10.0,
            },
            {
                "scenario": "ignored,date=2024",
                "region": "USA",
                "subRegion": "IA",
                "param": "elecFinalBySecTWh",
                "xLabel": "Year",
                "x": 2010,
                "vintage": "Vint_2010",
                "units": "Final Electricity by Sector (TWh)",
                "value": 30.0,
            },
            {
                "scenario": "ignored,date=2024",
                "region": "USA",
                "subRegion": "DC",
                "param": "elecFinalBySecTWh",
                "xLabel": "Year",
                "x": 2000,
                "vintage": "Vint_2000",
                "units": "Final Electricity by Sector (TWh)",
                "value": 2.0,
            },
        ]
    ).to_csv(gcam, index=False)

    targets = read_gcam_state_targets(tmp_path, states=("IA", "DC"), years=(2005,))

    ia = targets[targets["state_abbr"].eq("IA")].iloc[0]
    assert ia["load_case"] == "gcam_rcp45cooler_ssp3"
    assert ia["gcam_state_annual_load_twh"] == 20.0


def test_state_scenario_frame_uses_raw_and_gcam_wide_load_columns():
    load = pd.DataFrame(
        {
            "time_utc": ["2020-01-01T00:00:00Z", "2020-01-01T01:00:00Z"],
            "load_mw__raw": [100.0, 110.0],
            "load_mw__gcam_rcp45cooler_ssp3": [120.0, 132.0],
        }
    )
    wind = pd.DataFrame({"time_utc": load["time_utc"], "wind_cf": [0.5, 0.25]})
    solar = pd.DataFrame({"time_utc": load["time_utc"], "solar_cf": [0.1, 0.2]})

    frame = build_state_scenario_frame(
        load,
        wind,
        solar,
        wind_installed_mw=10.0,
        solar_installed_mw=20.0,
        generator_set="eia860_2024_operable",
        split_wind_shares=(0.0, 0.5, 1.0),
        include_eia860_operable=True,
    )

    assert "load_mw" not in frame.columns
    assert "net_load_mw" not in frame.columns
    assert {"load_mw__raw", "net_load_mw__raw", "load_mw__gcam_rcp45cooler_ssp3", "net_load_mw__gcam_rcp45cooler_ssp3"}.issubset(frame.columns)
    installed = frame[frame["scenario"].eq("installed_2024")].reset_index(drop=True)
    assert installed.loc[0, "net_load_mw__raw"] == 100.0 - 5.0 - 2.0
    assert installed.loc[0, "net_load_mw__gcam_rcp45cooler_ssp3"] == 120.0 - 5.0 - 2.0


def test_taiesm_state_config_plans_all_states_plus_dc():
    config = load_state_metrics_config(Path("configs/state/all_tell_states_2000_2099_taiesm1.yaml"))
    planned = planned_state_metric_builds(config, years={2000})

    assert len(planned) == 51
    assert "DC" in {row["state_abbr"] for row in planned}
    assert "MISO_SUBREGION_SUM" not in " ".join(str(row["reads"]) for row in planned)
    assert planned[0]["file_format"] == "parquet"
    assert "output_parquet" in planned[0]
    assert "output_csv" not in planned[0]
    assert Path(planned[0]["output_parquet"]).suffix == ".parquet"


def test_state_product_paths_use_parquet():
    config = load_state_metrics_config(Path("configs/state/all_tell_states_2000_2099_taiesm1.yaml"))
    years = (2000,)

    assert state_load_path(config, "IA", years).suffix == ".parquet"
    assert state_cf_path(config, "IA", years, kind="wind").suffix == ".parquet"
    assert state_cf_path(config, "IA", years, kind="solar").suffix == ".parquet"
    assert state_scenario_metrics_path(config, "IA", years).suffix == ".parquet"
