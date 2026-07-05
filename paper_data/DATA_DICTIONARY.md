# Data Dictionary

All packaged time series use UTC timestamps in `time_utc`. BA load and BA
weather retain the full UTC hourly calendar; the 2007-2023 period has 149016
unique hourly timestamps. Wind and solar capacity-factor products use the
renewable-model no-leap convention: Feb 29 is removed in leap years, while Dec
31 is retained, so 2007-2023 has 148920 unique hourly timestamps for nonzero
renewable CF series. Net-load files with renewable generation follow the same
no-leap CF calendar; zero-renewable BA fallbacks may retain the full load
calendar.

State hourly products are stored as Parquet files because the full-period state
tables include raw load plus eight GCAM load cases. BA hourly products remain
CSV.

## Products

| Product | Folder | Core columns | Units |
| --- | --- | --- | --- |
| BA load | `data/{source_bundle}_{period}/ba_load` | `time_utc`, `load_mw` | MW |
| BA weather | `data/{source_bundle}_{period}/ba_weather` | `time_utc`, `temperature_2m`, `specifichumidity_2m`, `windspeed_10m`, `ghi`, `relativehumidity_2m`, `pressure_0m` | C, kg/kg, m/s, W/m2, %, Pa |
| BA wind CF | `data/{source_bundle}_{period}/ba_wind_cf` | `time_utc`, `wind_cf` | capacity factor |
| BA solar CF | `data/{source_bundle}_{period}/ba_solar_cf` | `time_utc`, `solar_cf` | capacity factor |
| BA scenario metrics | `data/{source_bundle}_{period}/ba_scenario_metrics` | always: `time_utc`, `scenario`; when meaningful: `load_mw`, `wind_cf`, `solar_cf`, `wind_mw`, `solar_mw`, `net_load_mw`, `renew_cf_equiv` | mixed |
| Pooled-region scenario metrics | `data/{source_bundle}_{period}/pooled_scenario_metrics` | `time_utc`, `scenario`, `load_mw`, `wind_cf`, `solar_cf`, `wind_mw`, `solar_mw`, `net_load_mw`, `renew_cf_equiv` | mixed |
| State load | `data/{source_bundle}_{period}/state_load` | `time_utc`, `load_mw__raw`, `load_mw__gcam_*` | MW |
| State wind CF | `data/{source_bundle}_{period}/state_wind_cf` | `time_utc`, `wind_cf` | capacity factor |
| State solar CF | `data/{source_bundle}_{period}/state_solar_cf` | `time_utc`, `solar_cf` | capacity factor |
| State scenario metrics | `data/{source_bundle}_{period}/state_scenario_metrics` | `time_utc`, `scenario`, `wind_cf`, `solar_cf`, `wind_mw`, `solar_mw`, `renew_cf_equiv`, `load_mw__raw`, `net_load_mw__raw`, `load_mw__gcam_*`, `net_load_mw__gcam_*` | mixed |
| State pooled scenario metrics | `data/{source_bundle}_{period}/state_pooled_scenario_metrics` | `time_utc`, `scenario`, `load_mw`, `wind_cf`, `solar_cf`, `wind_mw`, `solar_mw`, `net_load_mw`, `renew_cf_equiv` | mixed |

The BA wind and solar CF products are no-scalar-loss reference
resource-availability profiles. Scalar loss assumptions are applied only when
net-load scenarios are built. Therefore the `wind_cf` and `solar_cf` columns in
the BA net-load product are the CF values used for the scenario after configured
loss assumptions are applied. In the current reference package the configured
wind and solar scalar losses are 0%, so these values match the reference CF
products.

## Notebook Support Inputs

`data/source_inputs/load_actuals/` contains packaged EIA-930 load-reference
CSVs used by the MISO load-method notebooks. `data/source_inputs/load_actuals_cleaned_<year>/`
contains cleaned BA load actuals for validation years available in the package,
and `data/source_inputs/load_actuals_cleaned_inventory.csv` records which
BA-years are present. `data/source_inputs/renewable_actuals/` contains packaged
MISO 2022 wind and solar EIA-930 generation actuals used by the renewable CF
validation notebook.

`data/source_inputs/net_load_loss_assumptions/` contains the packaged
machine-readable loss table used by the net-load notebooks. It records
`wind_loss_pct` and `solar_loss_pct` by BA so the loss layer is visible outside
the operational config.

`data/source_inputs/load_weather_source_periods_2007_2023.csv` documents the
load-weather source periods inside the combined `wtk_bchrrr_nsrdb` archive
bundle. TELL notebooks use `load_weather_source` from this table to show where
rolling weather predictors carry across years and where they reset.

`data/source_inputs/sam_configs/` contains the no-scalar-loss wind and solar SAM
configuration files used to create the reference renewable CF products. The
solar reference uses `i_pvwattsv8_single_axis_backtracking_no_losses.json`,
which keeps the PVWatts design settings and sets the aggregate scalar `losses`
field to 0.

`data/source_inputs/county_weather_provenance/arthur_county_point_selection_example/`
contains the real small-county Census/TIGER inputs used by
`county_weather_point_selection.ipynb`. The corresponding archive check compares
the notebook-computed Arthur County centroid and selected HSDS gids to the
packaged all-county outputs.

`data/source_inputs/county_weather_validation_h5/` contains the small county H5
targets used by the county HSDS/BA-weather reconstruction notebook. The notebook
writes or reuses its own scratch H5 files under `paper_data/notebook_outputs/`
and checks the resulting BA weather rows against the archived BA-weather CSV.

`data/source_inputs/eia860_2022_validation_config/`,
`data/source_inputs/eia860_2022_validation_site_weather_h5/`,
`data/source_inputs/eia860_2022_validation_site_cf_h5/`, and
`data/source_inputs/eia860_2022_validation_cf/` contain validation-only MISO
2022 renewable reconstruction targets for `power_curve_site_cf_validation.ipynb`.
These files are separate from the publication 2024-fleet CF products because the
validation compares modeled 2022 wind/solar generation against 2022 EIA-930
actual generation.

BA weather uses HSDS-native variable names. WTK 2007-2014 does not provide
`specifichumidity_2m` directly in this workflow, so wxdata derives it from
`temperature_2m`, `relativehumidity_2m`, and `pressure_0m`. BC-HRRR 2015-2023
provides `specifichumidity_2m` directly. NSRDB provides `ghi`.

## Naming

Packaged files follow:

```text
{BA_or_POOL}_{source_bundle}_{period}_{product_suffix}.csv
```

The historical source bundle is `wtk_bchrrr_nsrdb`: WTK supports 2007-2014 wind
and load weather, BC-HRRR supports 2015-2023 wind and load weather, and NSRDB
supports 2007-2023 solar and GHI.

## Missing Values

The package QA report counts missing values for every written file. The only
expected missing-value case is `renew_cf_equiv` in zero-renewable net-load rows,
where both `wind_mw` and `solar_mw` are zero and the equivalent renewable CF
denominator is undefined. Main paper analyses should use files passing the QA
checks or document any additional intentional missing-value handling.

## BA Identifiers

BA codes follow the wxdata balancing authority mapping. `MISO_SUBREGION_SUM` is
a pooled-region analysis aggregate of the six MISO subregion outputs. It lives
under `pooled_scenario_metrics`, not the BA product folders, and has no physical
BA weather product.
