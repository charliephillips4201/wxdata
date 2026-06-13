# Paper Data Notebooks

These notebooks are publication-facing companions to the paper data package. The
copies in this folder are the public versions used for the Zenodo archive. They
are organized around the same data flow as the paper: load forecast creation,
wind/solar capacity-factor creation, and net-load scenario analysis.

The notebooks are written to run from the extracted Zenodo package. They read
archived inputs under `paper_data/data/` and write any scratch outputs under
`paper_data/notebook_outputs/`.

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

Two audit labels are used consistently. `Archive Consistency Check` means the
notebook creates a notebook-generated version of an archived data product and
compares it directly to the packaged archive. `Packaged-Input Reproducibility Check`
means an analysis notebook consumed packaged inputs and wrote the expected
reviewer-facing tables or figures; those notebooks do not create separate
archived source products.

Information on HSDS can be found here: https://web.archive.org/web/20250423214155/https://nrel.github.io/rex/misc/examples.hsds.html
Information on tell can be found here: https://immm-sfa.github.io/tell/index.html

Scratch outputs created by notebook runs go to `paper_data/notebook_outputs/`.
That folder is a local run product, not archived source data.

The operational repo stores intermediate files by source and model-case
directories. The public package stores reviewer-facing period CSVs. These
notebooks use the packaged period CSVs when possible, but apply the same
equations and assumptions as the operational builders.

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

3. `tell_load_forecast_data_flow.ipynb`  
   Shows the main TELL load-forecast data flow for one selected BA. MISO is the
   default worked example, but the notebook is controlled by `BA_CODE` and is
   intended to demonstrate the general method: EIA-930 load cleaning, weather and
   calendar feature creation, TELL training inputs, forecast creation, and 2023
   validation. The archive consistency check compares the notebook-generated
   forecast with the packaged BA-load archive.

4. `all_ba_2023_load_forecast_validation.ipynb`  
   Validates the packaged 2023 load forecasts for all included BAs against
   cleaned EIA-930 actual load. This is the fastest notebook for checking the
   archived load forecast product across the full BA set. Its packaged-input
   reproducibility check verifies the validation tables and optional diagnostics.

5. `miso_subregion_load_forecast_validation.ipynb`  
   Documents the MISO-specific subregion check. It compares the direct total-MISO
   forecast with the sum of the six MISO subregion forecasts. Its packaged-input
   reproducibility check verifies the summed-subregion validation outputs.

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
   weighted-CF CSV outputs, then checks the weighted CF against archived 2022
   validation CF targets.

## Net Load And Scenario Pipeline

This pipeline starts from packaged load, wind CF, solar CF, and capacity
assumptions. It shows how net-load scenario files are checked and how the paper's
isolated-BA and pooling analyses are reproduced.

The renewable CF layer is intentionally separate from the loss layer:
weighted BA CF CSV = reference resource availability; net-load build config =
loss assumptions; net-load scenario output = CF after losses + MW + net load.

1. `miso_2023_net_load_scenarios.ipynb`  
   Creates notebook-generated MISO net-load scenarios from load, wind CF, solar
   CF, loss assumptions, and EIA-860 2024 operable capacity. The archive
   consistency check compares the generated scenario table with the packaged
   net-load archive. A 2022 appendix uses aligned EIA-860 2022 capacity and
   EIA-930 actual load/wind/solar to validate observed net-load behavior.

2. `isolated_ba_risk_analysis.ipynb`  
   Recreates the isolated-BA risk summaries used for the paper's monthly risk
   and event-duration figures. Its packaged-input reproducibility check verifies
   the generated figure tables and images.

3. `pairwise_pooling_heatmap.ipynb`  
   Recreates the pairwise pooling heatmaps, including avoided shortfall energy
   and avoided shortfall hours for ordered BA pairs. Its packaged-input
   reproducibility check verifies the ordered-pair audit CSV and heatmaps.

4. `anchor_pooling_paths.ipynb`  
   Recreates the anchor-BA pooling path analysis, including the ERCOT path plots
   used to show how pooling benefits change as more neighboring BAs are added.
   Its packaged-input reproducibility check verifies the path tables and figure.

5. `seasonal_reference_pooling_benefit_maps.ipynb`  
   Recreates the seasonal ERCOT partner-benefit tables and maps for Figures 8
   and 9. Its packaged-input reproducibility check verifies the seasonal output
   tables and map files.
