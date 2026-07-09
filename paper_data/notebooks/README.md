# Paper Data Notebooks

These notebooks are publication-facing companions to the paper data package. The
copies in this folder are the public versions used for the Zenodo archive. They
are organized around the same data flow as the paper: load forecast creation,
wind/solar capacity-factor creation, and net-load scenario analysis.

The notebooks are written to run from the extracted Zenodo package. They read
archived run inputs under `paper_data/data/wtk_bchrrr_nsrdb_2007_2023/`, shared
source inputs under `paper_data/data/source_inputs/`, and write scratch outputs
under `paper_data/notebook_outputs/wtk_bchrrr_nsrdb_2007_2023/`.

BA weather and load-forecast notebooks use the native HSDS-style BA weather
columns: `temperature_2m`, `specifichumidity_2m`, `windspeed_10m`, `ghi`,
`relativehumidity_2m`, and `pressure_0m`.

## Runtime Notes

Open Jupyter from `paper_data/notebooks` before running these notebooks. Most
notebooks use packaged data only by default. Core offline notebooks require
`pandas`, `numpy`, `matplotlib`, `scipy`, `h5py`, `geopandas`, `contextily`,
`openpyxl`, and IPython/Jupyter. The HSDS/reV/TELL method notebooks first check for their
notebook-generated H5/CSV outputs under `paper_data/notebook_outputs/`. If those
files already exist, the notebooks reuse them; otherwise, they regenerate them
and then run an archive consistency check against the packaged target files.
Those regeneration cells may require `h5pyd`, `NREL-reV`, `tell`, HSDS
credentials, an EIA API key, and network access. I have found Python 3.10 to
work best.

Data consistency check sections are used when a notebook creates a
notebook-generated version of an archived data product and compares it directly
to the packaged archive. Analysis notebooks that only consume packaged inputs do
not use packaged-input checks; they keep generated-output notes or displays only
when those help a reviewer follow an artifact or a non-obvious calculation.

Information on HSDS can be found here: https://web.archive.org/web/20250423214155/https://nrel.github.io/rex/misc/examples.hsds.html
Information on tell can be found here: https://immm-sfa.github.io/tell/index.html

Scratch outputs created by notebook runs go to `paper_data/notebook_outputs/`.
That folder is a local run product, not archived source data. Scenario-analysis
notebooks place outputs under a source-bundle/period subfolder.

The operational repo stores intermediate files by source and model-case
directories. The public package stores reviewer-facing period CSVs. These
notebooks use the packaged period CSVs when possible, but apply the same
equations and assumptions as the operational builders.

## End-To-End Process Flow

The notebooks are organized to show the full path from weather and plant inputs
to synchronized load, wind, solar, and analysis outputs. The operational commands
create the authoritative files; the notebooks expose the same method in a
reviewer-facing form.

![Paper data process flow](process_flow.svg)

| Flow step | Main product | Reviewer-facing notebook | Operational pathway | Packaged output |
|---|---|---|---|---|
| County weather points | Population-weighted county centroids and nearest HSDS grid points | `county_weather_point_selection.ipynb` | County population and TIGER internal-point processing | `data/source_inputs/county_weather_provenance/` |
| BA weather | BA-hour weather inputs for load forecasting | `county_hsds_download_and_ba_weather_aggregation.ipynb` | `wxdata county-weather download` and `wxdata county-weather aggregate` | `data/wtk_bchrrr_nsrdb_2007_2023/ba_weather/` |
| EIA-930 actuals | Hourly load, wind, and solar actuals | `eia930_actuals_download.ipynb` | `wxdata data download-actuals --config configs/ba/miso_pilot.yaml --execute` | `data/source_inputs/load_actuals/` and `data/source_inputs/renewable_actuals/` |
| TELL load forecasts | BA-hour load forecasts | `tell_load_forecast_data_flow.ipynb` | `wxdata load forecast --config configs/ba/all_bas_2007_2023_load.yaml --execute` | `data/wtk_bchrrr_nsrdb_2007_2023/ba_load/` |
| Load validation | 2023 forecast-vs-actual validation tables | `all_ba_2023_load_forecast_validation.ipynb` and `miso_subregion_load_forecast_validation.ipynb` | EIA-930 cleaned actuals plus packaged BA forecasts | Validation outputs under `notebook_outputs/` |
| EIA-860 renewable regridding | Renewable generator points matched to weather grids | `eia860_regridding_methodology.ipynb` | EIA-860 filtering and nearest-grid matching | `data/source_inputs/eia860_2024_filtered/` and `data/source_inputs/eia860_2024_regridded_points/` |
| Site weather and site CF | Renewable site-weather H5 and site-CF H5 | `power_curve_site_cf_validation.ipynb` | `wxdata site-weather download` and `wxdata rev-cf compute` | Validation H5 files under `data/source_inputs/eia860_2022_validation_*`; publication BA CFs under `data/wtk_bchrrr_nsrdb_2007_2023/ba_wind_cf/` and `data/wtk_bchrrr_nsrdb_2007_2023/ba_solar_cf/` |
| Weighted BA CF | BA-hour wind and solar CF | `power_curve_site_cf_validation.ipynb` | `wxdata weighted-cf compute --config configs/ba/all_bas_2007_2023_renewables.yaml --execute` | `data/wtk_bchrrr_nsrdb_2007_2023/ba_wind_cf/` and `data/wtk_bchrrr_nsrdb_2007_2023/ba_solar_cf/` |
| BA scenario metrics | Load, wind MW, solar MW, net load, and renewable-equivalent CF by scenario | `ba_scenario_metrics_generation.ipynb` | `wxdata net-load build --config configs/net_load/all_bas_2007_2023.yaml --execute` | `data/wtk_bchrrr_nsrdb_2007_2023/ba_scenario_metrics/` |
| State scenario metrics | State load, GCAM-scaled load, state wind/solar CF, net load, and renewable-equivalent CF by scenario | `state_scenario_metrics_generation.ipynb` | `wxdata state build --config configs/state/all_tell_states_2000_2099_taiesm1.yaml --execute` | `data/{source_bundle}_{period}/state_scenario_metrics/` as Parquet |
| Pooled-region scenario metrics | Copper-plate pooled load, renewable MW, net load, and renewable-equivalent CF | `pooled_region_scenario_metrics_generation.ipynb` | `wxdata pool build --config configs/pool/miso_subregion_sum_2007_2023.yaml --execute` | `data/wtk_bchrrr_nsrdb_2007_2023/pooled_scenario_metrics/` |
| State pooled-region scenario metrics | Copper-plate pooled state load, renewable MW, net load, and renewable-equivalent CF | `state_pooled_region_scenario_metrics_generation.ipynb` | `wxdata state build --config configs/state/all_tell_states_2000_2099_taiesm1.yaml --execute` with `pool.include: true` | `data/{source_bundle}_{period}/state_pooled_scenario_metrics/` as Parquet |
| Stress-event catalogs | High-load, high-net-load, and low-renewable-CF stress events | `ba_stress_event_catalog.ipynb` | Notebook analysis from packaged or pooled scenario metrics | `notebook_outputs/ba_stress_event_catalog/` |
| State stress and pooling analysis | State analogs of BA stress events, pairwise pooling, coalition paths, and seasonal pooling maps | `state_stress_event_catalog.ipynb`, `state_pairwise_pooling_heatmap.ipynb`, `state_reference_coalition_paths.ipynb`, and `state_seasonal_reference_pooling_benefit_maps.ipynb` | Notebook analysis from packaged state scenario metrics | Figure tables and plots under `notebook_outputs/` |
| State load-growth planning | Iowa GCAM load-growth resilience and Iowa-centered state pooling benefits | `state_load_growth_resilience_planning.ipynb` and `state_load_growth_pooling_benefits.ipynb` | Notebook analysis from packaged state scenario metrics | Planning tables under `notebook_outputs/` |
| Pairwise pooling analysis | Ordered-pair avoided shortfall heatmaps | `pairwise_pooling_heatmap.ipynb` | Notebook analysis from packaged scenario metrics | Figure tables and plots under `notebook_outputs/` |
| Coalition and seasonal pooling analysis | ERCOT coalition frontier and seasonal partner-benefit maps | `reference_ba_coalition_paths.ipynb` and `seasonal_reference_pooling_benefit_maps.ipynb` | Notebook analysis from packaged scenario metrics | Figure tables and plots under `notebook_outputs/` |

## Notebook-Only Process Flow

The diagram below removes operational commands and shows only the public Jupyter
notebooks. It is the cleanest view of what a reviewer can inspect directly from
the notebook folder.

![Notebook-only paper data process flow](process_flow_notebooks_only.svg)

| Notebook step | Notebook | What the notebook shows | Main handoff |
|---|---|---|---|
| 1 | `county_weather_point_selection.ipynb` | County population centroids and nearest HSDS grid-point selection | County-to-weather-point tables |
| 2 | `county_hsds_download_and_ba_weather_aggregation.ipynb` | County HSDS weather staging and population-weighted BA aggregation | BA weather table |
| 3 | `eia930_actuals_download.ipynb` | EIA-930 load, wind, and solar actual downloads for one BA | Raw actual load and renewable generation |
| 4 | `tell_load_forecast_data_flow.ipynb` | One-BA TELL load forecast workflow from EIA-930 load, BA weather, and calendar predictors | BA load forecast |
| 5 | `all_ba_2023_load_forecast_validation.ipynb` | All-BA 2023 forecast-vs-actual validation | Load validation metrics |
| 6 | `miso_subregion_load_forecast_validation.ipynb` | Direct total-MISO forecast compared with summed MISO subregion forecasts | MISO load subregion check |
| 7 | `eia860_regridding_methodology.ipynb` | EIA-860 renewable filtering, weather-grid matching, and MISO subregion mapping workbook | Regridded renewable site tables |
| 8 | `power_curve_site_cf_validation.ipynb` | Site weather, site CF, weighted BA CF, and 2022 actual-generation validation | Weighted BA wind/solar CF |
| 9 | `ba_scenario_metrics_generation.ipynb` | Load, wind CF, solar CF, capacity, losses, MW conversion, net load, and renewable-equivalent CF for one selected BA | BA scenario-metrics table |
| 10 | `state_scenario_metrics_generation.ipynb` | Iowa state load scaling, state wind/solar CF, capacity scenarios, raw net load, and GCAM net load | State scenario-metrics table |
| 11 | `pooled_region_scenario_metrics_generation.ipynb` | Pooled-region load, renewable MW, net load, renewable-equivalent CF, and pooled manifests | Pooled BA scenario-metrics table |
| 12 | `state_pooled_region_scenario_metrics_generation.ipynb` | Pooled state load, renewable MW, net load, renewable-equivalent CF, and operational comparison | Pooled state scenario-metrics table |
| 13 | `ba_stress_event_catalog.ipynb` | Isolated-BA and pooled-region stress-event catalogs, monthly event counts, monthly risk hours, and weather context | Stress-event catalog and figures |
| 14 | `state_stress_event_catalog.ipynb` | State analog of the BA stress-event catalog using raw state load and net load | State stress-event catalog |
| 15 | `pairwise_pooling_heatmap.ipynb` | Ordered BA-pair avoided shortfall energy and avoided shortfall hours | Pairwise BA pooling heatmaps |
| 16 | `state_pairwise_pooling_heatmap.ipynb` | Ordered state-pair avoided shortfall energy and avoided shortfall hours | Pairwise state pooling heatmaps |
| 17 | `reference_ba_coalition_paths.ipynb` | ERCOT coalition paths and best-frontier calculation | Coalition path figure |
| 18 | `state_reference_coalition_paths.ipynb` | Iowa state coalition paths and best-frontier calculation | State coalition path figure |
| 19 | `seasonal_reference_pooling_benefit_maps.ipynb` | Seasonal ERCOT partner-benefit maps | Seasonal BA pooling maps |
| 20 | `state_seasonal_reference_pooling_benefit_maps.ipynb` | Seasonal Iowa partner-benefit maps | Seasonal state pooling maps |
| 21 | `state_load_growth_resilience_planning.ipynb` | Iowa load-growth stress emergence and renewable buildout sensitivity across GCAM cases | State planning table |
| 22 | `state_load_growth_pooling_benefits.ipynb` | Iowa-centered pooling benefits across GCAM load-growth cases | State pooling planning table |

## Notebook Flow Gaps

The public notebooks show the method and reproduce or validate the archived
products, but a few production steps are still outside the notebook-only flow.
These gaps are intentional places where the operational `wxdata` builders remain
the source of truth.

| Missing or partial notebook coverage | Why it matters | Current source of truth |
|---|---|---|
| Full all-BA batch execution for load forecasts | `tell_load_forecast_data_flow.ipynb` is a one-BA method notebook; it does not loop over every BA and write the entire archive. | `configs/ba/all_bas_2007_2023_load.yaml` and the load forecast builder |
| Full all-BA production site-weather and site-CF H5 generation | `power_curve_site_cf_validation.ipynb` demonstrates and validates the renewable CF method, but does not recreate the full 2007-2023 site-weather/site-CF H5 production set for every BA. | Renewable site-weather, reV/PySAM, and weighted-CF builders |
| Full all-BA scenario-metrics batch execution | `ba_scenario_metrics_generation.ipynb` reconstructs one selected BA at a time; it does not batch-write every BA scenario-metrics file. | `configs/net_load/all_bas_2007_2023.yaml` and the net-load builder |
| Full operational `MISO_SUBREGION_SUM` scenario-metrics construction | The notebooks validate and demonstrate pooled-region math, but the operational aggregate is built from subregion scenario metrics before packaging. | `wxdata pool build` and `src/wxdata/pool.py` |
| Release packaging and ZIP creation | The notebooks consume or reconstruct data products; they do not build the final Zenodo release bundles. | `scripts/package_paper_dataset.py` and `scripts/build_paper_release_archives.py` |

## MISO Subregion Handling

MISO has one direct total-MISO pathway and one subregion pathway. The total-MISO
site-weather and site-CF H5 files are canonical. The six renewable subregion CF
series are derived from those total-MISO H5 files, not from separate subregion
site-weather downloads.

The archived workbook
`data/source_inputs/eia860_2024_regridded_points/eia860_2024_operable_miso_subregions.xlsx`
maps total-MISO renewable `gid` rows to `miso_lrz`, `ba_code`, and `ba_number`.
The relevant subregion BA codes are `MISO_0001`, `MISO_0004`, `MISO_0006`,
`MISO_0027`, `MISO_0035`, and `MISO_8910`.

The operational split happens in four places:

1. `site_weather.py` and `rev_cf.py` keep site-weather and site-CF H5 files at
   the total-MISO level.
2. `weighted_cf.py` filters the total-MISO H5 by `ba_code` metadata and writes
   subregion weighted-CF CSVs.
3. `net_load.py` builds BA scenario-metrics files for each MISO subregion.
4. `pool.py` builds `MISO_SUBREGION_SUM` by summing subregion load, subregion
   wind MW, and subregion solar MW, then recomputing aggregate wind CF, solar
   CF, renewable-equivalent CF, and net load.

`power_curve_site_cf_validation.ipynb` includes an appendix that demonstrates
the second step directly: it maps total-MISO renewable sites from `miso_lrz` to
subregion `ba_code`, filters the total-MISO site-CF H5 by that code, and
nameplate-weights each subregion.

The direct total-MISO load forecast and the sum of the six MISO subregion load
forecasts are compared in `miso_subregion_load_forecast_validation.ipynb`.

## BA Coverage And Type

The table below comes from
`paper_data/manifests/eia860_2024_operable_capacity_manifest_wtk_bchrrr_nsrdb_2007_2023.csv`.
It currently covers 68 BA rows, including the six MISO subregions.

| BA type | BA count |
|---|---:|
| load + solar only | 16 |
| load + wind + solar | 35 |
| load only | 9 |
| solar only | 3 |
| wind and solar only | 2 |
| wind only | 3 |

| BA | Full name | BA type | Interconnection |
|---|---|---|---|
| AEC | PowerSouth Energy Cooperative | load only | eastern |
| AECI | Associated Electric Cooperative, Inc. | load + wind + solar | eastern |
| AVA | Avista Corporation | load + wind + solar | western |
| AVRN | Avangrid Renewables LLC | wind and solar only | western |
| AZPS | Arizona Public Service Company | load + wind + solar | western |
| BANC | Balancing Authority of Northern California | load + solar only | western |
| BPAT | Bonneville Power Administration | load + wind + solar | western |
| CHPD | Public Utility District No. 1 of Chelan County | load only | western |
| CISO | California Independent System Operator | load + wind + solar | western |
| CPLE | Duke Energy Progress East | load + solar only | eastern |
| CPLW | Duke Energy Progress West | solar only | eastern |
| DOPD | Public Utility District No. 1 of Douglas County | load only | western |
| DUK | Duke Energy Carolinas | load + solar only | eastern |
| EPE | El Paso Electric Company | load + wind + solar | western |
| ERCO | Electric Reliability Council of Texas, Inc. | load + wind + solar | texas |
| FMPP | Florida Municipal Power Pool | load + solar only | eastern |
| FPC | Duke Energy Florida Inc. | load + solar only | eastern |
| FPL | Florida Power & Light Company | load + solar only | eastern |
| GCPD | Public Utility District No. 2 of Grant County, Washington | load only | western |
| GRIS | Gridforce South | wind only | western |
| GVL | Gainesville Regional Utilities | load + solar only | eastern |
| GWA | NaturEner Power Watch, LLC | wind only | western |
| HECO | Hawaiian Electric Co Inc | solar only | other |
| HST | City of Homestead | load only | eastern |
| IID | Imperial Irrigation District | load + solar only | western |
| IPCO | Idaho Power Company | load + wind + solar | western |
| ISNE | ISO New England Inc. | load + wind + solar | eastern |
| JEA | JEA | load + solar only | eastern |
| LDWP | Los Angeles Department of Water and Power | load + wind + solar | western |
| LGEE | Louisville Gas and Electric Company and Kentucky Utilities Company | load + solar only | eastern |
| MISO | Midcontinent Independent System Operator, Inc. | load + wind + solar | eastern |
| MISO_0001 | MISO subregion 0001 | load + wind + solar | eastern |
| MISO_0004 | MISO subregion 0004 | load + wind + solar | eastern |
| MISO_0006 | MISO subregion 0006 | load + wind + solar | eastern |
| MISO_0027 | MISO subregion 0027 | load + wind + solar | eastern |
| MISO_0035 | MISO subregion 0035 | load + wind + solar | eastern |
| MISO_8910 | MISO subregion 8910 | load + wind + solar | eastern |
| NBSO | New Brunswick System Operator | wind and solar only | eastern |
| NEVP | Nevada Power Company | load + wind + solar | western |
| NSB | New Smyrna Beach Utilities Commission | load only | eastern |
| NWMT | NorthWestern Energy | load + wind + solar | western |
| NYIS | New York Independent System Operator | load + wind + solar | eastern |
| PACE | PacifiCorp - East | load + wind + solar | western |
| PACW | PacifiCorp - West | load + wind + solar | western |
| PGE | Portland General Electric Company | load + wind + solar | western |
| PJM | PJM Interconnection, LLC | load + wind + solar | eastern |
| PNM | Public Service Company of New Mexico | load + wind + solar | western |
| PSCO | Public Service Company of Colorado | load + wind + solar | western |
| PSEI | Puget Sound Energy | load + wind + solar | western |
| SC | South Carolina Public Service Authority | load + solar only | eastern |
| SCEG | Dominion Energy South Carolina | load + solar only | eastern |
| SCL | Seattle City Light | load only | western |
| SEC | Seminole Electric Cooperative | load + solar only | eastern |
| SEPA | Southeastern Power Administration | solar only | eastern |
| SOCO | Southern Company Services, Inc. - Transmission | load + solar only | eastern |
| SPA | Southwestern Power Administration | load + wind + solar | eastern |
| SRP | Salt River Project | load + wind + solar | western |
| SWPP | Southwest Power Pool | load + wind + solar | eastern |
| TAL | City of Tallahassee | load + solar only | eastern |
| TEC | Tampa Electric Company | load + solar only | eastern |
| TEPC | Tucson Electric Power Company | load + wind + solar | western |
| TIDC | Turlock Irrigation District | load only | western |
| TPWR | City of Tacoma Department of Public Utilities Light Division | load only | western |
| TVA | Tennessee Valley Authority | load + wind + solar | eastern |
| WACM | Western Area Power Administration - Rocky Mountain Region | load + wind + solar | western |
| WALC | Western Area Power Administration - Desert Southwest Region | load + wind + solar | western |
| WAUW | Western Area Power Administration UGP West | load + wind + solar | western |
| WWA | NaturEner Wind Watch, LLC | wind only | western |

## Notebook Style Rule

Notebook code should keep variables that represent real method or data-flow
concepts, and remove aliases that only rename another variable. Avoid extra
variable definitions unless they name a real concept or materially improve
readability. Displays should teach the method, show an important handoff, or
clarify a non-obvious calculation; they should not merely prove that code ran.
Prefer strict failure over permissive fallback when an expected input, column,
BA, or scenario is missing.

Avoid generic run-settings cells. Define constants where they first become part of the method: dataset selectors in the first data-selection cell, source bundle and period labels where paths are first built, HSDS/API settings where HSDS is first accessed, and plot controls in the plotting cells they control. Do not create replacement settings buckets under another name.

Prefer passing explicit metadata tables or dictionaries into notebook functions instead of deriving extra control variables from the dataset inside the function. If a script needs details such as source columns, BA type, scenario membership, risk direction, threshold settings, or capacity metadata, make those details visible in a DataFrame or dictionary first, then let the function consume that input directly. This keeps reviewer-facing code closer to the written method and avoids hidden inference scattered through helper logic.

When reviewing notebooks for cleanup, identify scaffolding aggressively but
confirm borderline removals before deleting them. Scaffolding includes duplicate
aliases, generic output inventories, permissive "use whatever exists" filters,
and display tables that do not help a reviewer follow the method.

Use the minimum pandas operation needed for the transformation. Do not specify
pandas arguments when they are already defaults, and avoid `reindex`, repeated
column slicing, `.copy()`, or other pandas mechanics unless they intentionally
change shape, order, type, or prevent a known warning. If unusual pandas behavior
needs explanation, use a concise inline comment rather than redundant arguments.
Prefer one-line formatting for most notebook operations, even when lines are
somewhat long, so the procedural flow stays compact. Use multi-line formatting
for long data structures such as DataFrames, dictionaries, lists of output
columns, or schema-like row mappings where the vertical layout helps reviewers
scan the contents.

## Load Forecast Pipeline

This pipeline explains how county weather points become BA-level weather inputs,
how those inputs are used by TELL to create BA load forecasts, and how the 2023
forecasts are validated against EIA-930 load.

1. `county_weather_point_selection.ipynb`  
   Shows how Census block population and TIGER block internal points are used to
   calculate population-weighted county centroids for a real Arthur County,
   Nebraska example, then how those county centroids are matched to nearest HSDS
   weather grid points. The archive check compares the notebook result to the
   packaged all-county centroid and grid-match tables.

2. `county_hsds_download_and_ba_weather_aggregation.ipynb`  
   Shows the downstream county-weather workflow: selected county HSDS points,
   HSDS county weather download into H5 staging files, and population-weighted
   aggregation from county weather to BA-level weather. The archive check
   compares the notebook BA-weather reconstruction with the packaged BA-weather
   CSV for the same timestamps.

3. `eia930_actuals_download.ipynb`  
   Downloads EIA-930 hourly load, wind generation, and solar generation for one
   selected BA, then validates the downloaded series against the packaged raw
   actuals used by the paper notebooks. MISO is the default worked example, and
   MISO subregion load download calls are kept in an appendix.

4. `tell_load_forecast_data_flow.ipynb`  
   Shows the main TELL load-forecast data flow for one selected BA. MISO is the
   default worked example, but the notebook is controlled by `BA_CODE` and is
   intended to demonstrate the general method: EIA-930 load cleaning, weather and
   calendar feature creation, TELL training inputs, forecast creation, and 2023
   validation. The packaged consistency check compares the notebook-generated
   forecast with the packaged BA-load archive.

5. `all_ba_2023_load_forecast_validation.ipynb`  
   Validates the packaged 2023 load forecasts for all included BAs against
   cleaned EIA-930 actual load. This is the fastest notebook for checking the
   archived load forecast product across the full BA set. Its validation output
   summary inventories the validation tables and optional diagnostics.

6. `miso_subregion_load_forecast_validation.ipynb`  
   Documents the MISO-specific subregion check. It compares the direct total-MISO
   forecast with the sum of the six MISO subregion forecasts. Its validation
   output summary inventories the summed-subregion validation outputs.

## Wind/Solar CF Pipeline

This pipeline explains how EIA-860 renewable plants are converted into weather
grid points, how wind and solar site-level capacity factors are generated, and
how BA-level capacity factors are validated.

1. `eia860_regridding_methodology.ipynb`  
   Shows the raw EIA-860 workflow: plant and generator workbook merge, renewable
   generator filtering, BA filtering, and nearest weather grid-point selection.

2. `power_curve_site_cf_validation.ipynb`  
   Shows the renewable site CF method and MISO worked validation. The validation
   uses 2022 EIA-860 capacity inputs for the 2022 actual-generation comparison.
   It regenerates or reuses notebook-local site-weather H5, site-CF H5, and
   weighted-CF CSV outputs, checks the weighted CF against archived 2022
   validation CF targets, and includes an appendix showing the MISO subregion
   weighted-CF split from the total-MISO site-CF H5.

## Net Load And Scenario Pipeline

This pipeline starts from packaged load, wind CF, solar CF, and capacity
assumptions. It shows how net-load scenario files are checked and how the paper's
isolated-BA and pooling analyses are reproduced.

The renewable CF layer is intentionally separate from the loss layer:
weighted BA CF CSV = reference resource availability; net-load build config =
loss assumptions; net-load scenario output = CF after losses + MW + net load.

1. `ba_scenario_metrics_generation.ipynb`
   Creates notebook-generated BA scenario metrics from load, wind CF, solar CF,
   loss assumptions, and EIA-860 2024 operable capacity metadata. MISO is the
   default worked example, but the main workflow is controlled by `BA_CODE` and
   handles load-only, renewable-only, and mixed BA types. The packaged
   consistency check compares the generated scenario table with the archived
   BA scenario-metrics table. A 2022 appendix keeps the MISO-specific
   EIA-930 actual load/wind/solar comparison.

2. `state_scenario_metrics_generation.ipynb`
   Mirrors the official TELL quickstarter forward-execution structure for an
   Iowa state example: BA hourly load, county service-territory mapping,
   TELL-shaped static 2020 county population, state hourly load, and GCAM-USA
   scaling. It then extends the resulting state load into state wind/solar CF,
   net load, and renewable scenario metrics. MISO load uses only the six MISO
   subregions, never total MISO or `MISO_SUBREGION_SUM`.

3. `state_pooled_region_scenario_metrics_generation.ipynb`
   Builds notebook-generated pooled state scenario metrics from packaged state
   scenario metrics, using a selected state load case such as `raw`. It
   compares against the operational `wxdata state build` pooled output when
   that file is available.

4. `pooled_region_scenario_metrics_generation.ipynb`
   Builds notebook-generated pooled-region scenario metrics from packaged BA
   scenario metrics, with `MISO_SUBREGION_SUM` as the default pooled example. It
   defines the pooled members, pools load and renewable MW, and writes the
   notebook copy under the run-scoped notebook outputs folder.

5. `ba_stress_event_catalog.ipynb`
   Builds BA stress event catalogs for high-risk load/net-load and
   low-renewable-CF periods using grouped thresholds. Figure 10 counts monthly
   events, Figure 11 reconstructs monthly raw risk hours from the catalogs, and
   an appendix links one long stress event to satellite and NARR weather
   context.

6. `state_stress_event_catalog.ipynb`, `state_pairwise_pooling_heatmap.ipynb`,
   `state_reference_coalition_paths.ipynb`, and
   `state_seasonal_reference_pooling_benefit_maps.ipynb`
   are raw state analogs of the BA stress and pooling notebooks. Their intended
   method differences are limited to configuration, state input paths, state
   output paths, region labels, and reading `load_mw__raw` /
   `net_load_mw__raw`. `notebook_diff_audit.py` checks code-cell differences
   against the BA notebooks.

7. `state_load_growth_resilience_planning.ipynb`
   Uses Iowa's raw and GCAM-scaled state net-load columns to evaluate when
   stress hours emerge in rolling 10-year windows and how much added renewable
   capacity is needed under sliding wind/solar mixes. P95 is the default
   threshold, with P90 and P99 kept in the threshold table.

8. `state_load_growth_pooling_benefits.ipynb`
   Applies the same threshold-relative pooling setup to Iowa and selected state
   partners across the raw and GCAM load cases. It writes Iowa-centered pooling
   planning tables with avoided stress hours and avoided stress MWh.

9. `pairwise_pooling_heatmap.ipynb`
   Measures avoided shortfall energy and avoided shortfall hours for ordered BA
   pairs. It is the method-reference pooling notebook: a simple two-BA example
   defines the helper functions, then the notebook applies those helpers to all
   selected BA pairs and plots the heatmaps. An appendix repeats the
   mean-load-normalized avoided-energy-shortfall heatmap for synthetic
   wind/solar portfolio scenarios.

10. `reference_ba_coalition_paths.ipynb`
   Measures how ERCOT's residual shortfall changes as more partner BAs are
   allowed to pool with ERCOT. It follows the same raw and mean-load-normalized
   input structure as the pairwise notebook, keeps a compact worked
   ERCOT-plus-one-partner coalition example, evaluates every ERCOT coalition,
   and builds the global-best frontier for Figure 7.

11. `seasonal_reference_pooling_benefit_maps.ipynb`
   Applies the pairwise ordered-pair helper to ERCOT and one partner BA at a
   time after filtering hours to summer or winter. It reports only the
   mean-load-normalized branch, writes the ranked seasonal partner-benefit CSVs,
   and plots the Figure 8 and Figure 9 maps.

The BA and raw state pooling notebooks use the same setup where the math is
shared: read scenario files, pivot to `load_pivot_df` and `net_load_pivot_df`,
calculate `delta_mw`, and calculate `mean_load_normalized_delta`. They also use
shared role names. `reference_ba` is the region whose shortfall, residual, or
benefit is measured; `partner_ba` is a single paired region; and
`coalition_members` is the full evaluated pool. The state analog notebooks keep
those variable names so the equations remain visually symmetric with the BA
notebooks.
