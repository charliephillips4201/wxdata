# wxdata Data Contracts

## Final Hourly Outputs

The bare-bones repository writes three reusable final hourly products.

Load forecast output:

| Column | Meaning |
| --- | --- |
| `time_utc` | UTC timestamp in ISO format. |
| `load_mw` | Hourly load in MW. |

Weighted wind CF output:

| Column | Meaning |
| --- | --- |
| `time_utc` | UTC timestamp. |
| `wind_cf` | Capacity-weighted wind capacity factor. |

Weighted solar CF output:

| Column | Meaning |
| --- | --- |
| `time_utc` | UTC timestamp. |
| `solar_cf` | Capacity-weighted solar capacity factor. |

Net-load scenario building applies installed-capacity or hypothetical wind/solar
mixes plus configured scalar-loss assumptions to these reference CFs to
calculate `wind_mw`, `solar_mw`, and `net_load_mw`.

Weather HDF5 output:

| Dataset | Meaning |
| --- | --- |
| `time_utc` | UTC hourly timestamps. |
| `gids` | HSDS resource grid IDs. |
| `nameplate_mw` | Resource-point capacity weights. |
| wind variables | `temperature_2m`, `pressure_0m`, `windspeed_100m`, `winddirection_100m`. |
| solar variables | `dni`, `dhi`, `ghi`, `air_temperature`, `wind_speed`. |

## Numeric Precision

wxdata intentionally uses different numeric precision for different kinds of
data.

| Data type | Storage | Precision rule |
| --- | --- | --- |
| County weather H5 variables | HDF5 datasets | Store large hourly weather arrays as `float32`. |
| Site weather H5 variables | HDF5 datasets | Store large hourly weather arrays as `float32`. |
| Site CF H5 values | HDF5 datasets | Store large hourly capacity-factor arrays as `float32`. |
| Coordinate metadata | HDF5 datasets | Store `latitude` and `longitude` as `float64`. |
| BA weather | CSV | Write CSV text; pandas reads numeric columns as `float64`. |
| BA weighted CF | CSV | Write CSV text; pandas reads numeric columns as `float64`. |
| BA load | CSV | Write CSV text; pandas reads numeric columns as `float64`. |
| State hourly products | Parquet | Write long state load, CF, scenario-metric, and pooled scenario-metric tables as compressed Parquet. |

This is deliberate. The hourly weather and CF arrays are the large files, so
`float32` keeps downloads and local storage manageable. Latitude and longitude
are small metadata arrays used to identify or map points, so keeping them as
`float64` costs little and avoids unnecessary coordinate rounding.

Aggregation and modeling code should use normal pandas/NumPy defaults
(`float64`) unless a specific H5 write step is intentionally storing a large
hourly array as `float32`. Final BA-level products remain CSV files because
they are meant to be easy to inspect and use in notebooks. Full-period state
products are wider and much larger because they include GCAM load cases, so
state hourly products use Parquet while state manifests remain CSV.

Validation comparisons use current wxdata schemas only. Do not rename legacy
columns or compare shared subsets to make old files pass; a schema mismatch is
a failing comparison that should be inspected.

Weather HDF5 files mirror the NREL HSDS path below `/nrel`:

| Product | Local path pattern |
| --- | --- |
| county load weather | `{local_data_root}/county_weather/{hsds_relative_path}` |
| renewable site weather | `{local_data_root}/site_weather/{hsds_relative_parent}/{generator_set}/{BA_CODE}_{wind\|solar}_{year}.h5` |

For example, BCHRRR files live below `wtk/bchrrr/v1.0.0`, WTK below
`wtk/conus`, NSRDB below `nsrdb/GOES/aggregated/v4.0.0`, and Sup3rCC below
`sup3rcc/{model}` including any version subfolder such as `v0.2.2`.
County load-weather H5 files are shared national inputs listed in
`configs/national/county_weather.yaml`; they are not BA-specific.

Generated products use one folder per product. Renewable products add one
compact generator-set folder such as `eia860_2024_operable` so EIA operable,
EIA proposed, and future interconnection-queue mappings cannot overwrite each
other. Filenames use role labels instead of double-underscore source joins:

| Product | Local path pattern |
| --- | --- |
| EIA actuals | `{local_data_root}/actuals/eia930/{BA_CODE}_{load\|wind\|solar}_{year}.csv` |
| cleaned EIA load actuals | `{local_data_root}/actuals/eia930/{BA_CODE}_cleaned_load_{year}.csv` |
| BA load weather | `{local_data_root}/ba_weather/{hsds_relative_parent\|mixed/source_label}/{BA_CODE}_{load_source}_{year}.csv` |
| site CF | `{local_data_root}/site_cf/{hsds_relative_parent}/{generator_set}/{cf_dataset}/{BA_CODE}_{wind\|solar}_{source_label}_{year}.h5` |
| weighted CF | `{local_data_root}/ba_cf/{hsds_relative_parent}/{generator_set}/{cf_dataset}/{BA_CODE}_{wind\|solar}_{source_label}_{year}.csv` |
| load forecast | `{local_data_root}/ba_load/{hsds_relative_parent\|mixed/source_label}/{BA_CODE}_{load_source_label}_{year}.csv` |
| state load | `{local_data_root}/state_load/mixed/{source_bundle}/{STATE}_{source_bundle}_{start_year}_{end_year}_load.parquet` |
| state wind/solar CF | `{local_data_root}/state_{wind\|solar}_cf/mixed/{source_bundle}/{generator_set}/{cf_dataset}/{STATE}_{source_bundle}_{start_year}_{end_year}_{wind\|solar}_cf.parquet` |
| state scenario metrics | `{local_data_root}/state_scenario_metrics/mixed/{source_bundle}/{generator_set}/{model_case}/{STATE}_{source_bundle}_{start_year}_{end_year}_scenario_metrics.parquet` |
| state pooled scenario metrics | `{local_data_root}/state_pooled_scenario_metrics/mixed/{source_bundle}/{generator_set}/{model_case}/{POOL}_{load_case}_{source_bundle}_{start_year}_{end_year}_scenario_metrics.parquet` |
| TELL work files | `{local_data_root}/tell/{BA_CODE}/{tell_region}/...` |
| TELL load models | `{local_data_root}/load_models/{BA_CODE}/{tell_region}/...` |

Site-CF H5 files and BA-level weighted CF CSVs mirror the same HSDS parent
folder as site-weather H5 files and add the SAM/CF dataset stem as a folder,
for example
`i_pvwattsv8_single_axis_backtracking_no_losses` or
`wind_gen_standard_no_losses_2`.
BA load weather and load forecasts also use the HSDS parent when a single
source owns the artifact. Mixed load sources such as `bchrrr_nsrdb` use
`mixed/{source_label}` instead of pretending to have one HSDS parent.

Raw EIA-930 actuals are written by `wxdata data download-actuals`. Cleaned
EIA-930 load actuals are written by `wxdata data clean-actuals --kind load`.
The cleaned output columns are strict:

| Column | Meaning |
| --- | --- |
| `time_utc` | UTC hourly timestamp in ISO format. |
| `load_actual_mw_raw` | Raw EIA-930 demand value after timestamp normalization. |
| `load_actual_mw_clean` | Cleaned demand value used by wxdata load workflows. |
| `load_clean_flag` | True when the row was removed from the cleaned series. |
| `load_flag_missing_nonpositive` | True when raw load is missing or not positive. |
| `load_flag_same_hour_7d_median_outlier` | True when the same-local-hour rolling median rule flags the row. |
| `load_clean_reason` | Pipe-delimited reason labels for flagged rows. |

Small reusable mapping inputs stay inside the repository under `inputs/`.
`{local_data_root}` is reserved for downloaded weather, BA-level CSV products,
manifests, plots, and model work files.

## Repository Inputs

| Input | Repository path pattern |
| --- | --- |
| county centroid grid IDs | `inputs/county_centroids/county_population_centroids_regridded.csv` |
| county-to-BA mapping | `inputs/county_mapping/ba_service_territory_2019.csv` |
| county populations | `inputs/population/county_populations_2000_to_2020.csv` |
| TELL-shaped static county population | `paper_data/data/source_inputs/population/static_county_population_2020_2000_2099.csv` |
| TELL load history | `inputs/load_actuals/{BA_CODE}_hourly_load.csv` |
| renewable site grid IDs | `inputs/regridded_points/{generator_set}/{BA_CODE}_{source_label}.csv` |
| MISO renewable subregions | `inputs/miso_subregions/{generator_set}_miso_subregions.xlsx` |

MISO has both direct total-BA products and six direct subregion products. The
pipeline does not save a summed-subregion MISO output; that comparison belongs
in analysis notebooks or validation reports.

State load construction uses the same county-to-BA mapping plus a TELL-shaped
static population table where `Population = pop_2020` is repeated for each year
from 2000 through 2099. This keeps the state-load code aligned with the TELL
quickstarter population-forward-execution pattern while making the static
population assumption explicit. The state builder excludes non-load or
out-of-scope BA contributors listed in config, recomputes
`BA_Population_Fraction`, and then allocates modeled BA/subregion load to
states and DC.
For MISO state load, only the six explicit MISO subregion codes are valid
inputs; total `MISO` and `MISO_SUBREGION_SUM` are excluded. State load outputs
keep raw load as `load_mw__raw` and GCAM-USA scaled load cases as
`load_mw__gcam_*`. State scenario metrics keep the corresponding
`net_load_mw__raw` and `net_load_mw__gcam_*` columns wide instead of expanding
load cases into extra scenario rows.

Only total MISO regridded input files may carry a starter `miso_lrz` column.
The reviewed runtime source for renewable MISO subregions is the XLSX spreadsheet
under `inputs/miso_subregions/`. That spreadsheet has one row per
`generator_set`, `source_key`, and `gid`, including separate rows for each
Sup3RCC model/version/scenario. It maps each total-MISO renewable `gid` to
`miso_lrz`, `ba_code`, and `ba_number`. If the MISO Market shapefile misses a
point, the spreadsheet can be edited manually and normal wxdata commands will
use the edited BA-code assignments without extra CLI arguments.

For Sup3RCC, the registry supplies compact model/version labels because
different Sup3RCC runs can use different grids. Regridded input filenames
already include the source family, for example
`SWPP_sup3rcc_wind_ecearth3cc_ssp245_v022.csv`. Dataset-facing output source
labels also carry the source family prefix, for example
`SWPP_sup3rcc_ecearth3cc_ssp245_v022_2015.csv`.

If any BA or MISO renewable subregion has no installed sites for a source, the
canonical mapping is a header-only CSV for that `{BA_CODE}_{source}` pair.
Downstream site-weather and site-CF HDF5 files may then have zero site columns,
and the BA-level weighted CF CSV is written with zero CF values for that
technology.

## BA Weather Schema

BA load-weather CSVs must use exactly these current weather feature names:

```text
time_utc, temperature_2m, specifichumidity_2m, windspeed_10m, ghi, relativehumidity_2m, pressure_0m
```

Do not accept or emit `temp`, `q`, `wind`, `rh`, or `pressure_hpa`. WTK
specific humidity is derived from `temperature_2m`, `relativehumidity_2m`, and
`pressure_0m`; BC-HRRR reads `specifichumidity_2m` directly.

## Time Rules

- Store final timestamps in UTC.
- Treat naive timestamps as UTC only at explicit adapter boundaries.
- Preserve leap-year intent: complete leap years have 8784 hourly rows and
  non-leap years have 8760.
- Any Feb. 29 dropping must be a named transform, not an accidental merge side
  effect.

## Source Case Rules

- Source year ranges live in config, not in Python constants.
- Overlap is allowed. For example, 2015-2023 can appear once as
  BCHRRR/NSRDB historical reference and again as Sup3rCC comparison.
- Outputs must carry source labels so overlapping runs do not overwrite or get
  mistaken for one another.

## Identifier Rules

- Use string region codes at workflow boundaries.
- Use `BA_CODE` for public BA identifiers in dataset-facing CSVs.
- Use stock BA codes like `MISO` and `PJM` for stock BAs.
- Use explicit custom subregion codes like `MISO_0035`.
- Numeric TELL region IDs, such as MISO subregion `0001`, are internal
  `tell_region` metadata and should not be the public output identifier.
