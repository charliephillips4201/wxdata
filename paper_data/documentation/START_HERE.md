# Start Here

This GitHub companion contains the editable, reviewer-facing notebooks, compact
embedded outputs, documentation, and small supporting inputs. The large curated
hourly data are distributed separately through Zenodo DOI
[10.5281/zenodo.21844870](https://doi.org/10.5281/zenodo.21844870).

## Set up the notebooks

1. Clone the GitHub repository.
2. Create the environment with `conda env create -f environment.yml`, then run
   `conda activate wxdata` and `python -m pip install -e .`.
3. Download `wxdata_historical_2007_2023.zip` and
   `wxdata_taiesm_curated_2000_2099.zip` from the Zenodo record.
4. Extract both ZIPs into `paper_data/data/`. The GitHub-provided
   `source_inputs/` folder remains beside the two extracted dataset folders.
5. Run `python scripts/check_github_notebooks.py --require-data`.
6. Start Jupyter from `paper_data/` and open a notebook in its category folder.

See [`NOTEBOOK_INPUTS.md`](NOTEBOOK_INPUTS.md) for the exact input boundary and
[`../data/README.md`](../data/README.md) for the expected extracted layout.

## Recommended route

The curated route contains 17 notebooks: eight data-flow, four validation, and
five analysis notebooks.

### `data_flow/`

Follow these notebooks in order:

1. [`county_weather_point_selection.ipynb`](../data_flow/county_weather_point_selection.ipynb)
   — select representative county grid points.
2. [`county_hsds_download_and_ba_weather_aggregation.ipynb`](../data_flow/county_hsds_download_and_ba_weather_aggregation.ipynb)
   — download county weather, aggregate it to BAs, and show the state aggregation extension.
3. [`tell_load_forecast_data_flow.ipynb`](../data_flow/tell_load_forecast_data_flow.ipynb)
   — train, validate, and apply TELL.
4. [`eia860_regridding_methodology.ipynb`](../data_flow/eia860_regridding_methodology.ipynb)
   — map EIA-860 plants to weather grids.
5. [`site_cf_generation_ba_weighting_validation.ipynb`](../data_flow/site_cf_generation_ba_weighting_validation.ipynb)
   — generate site CF, aggregate it to BAs, validate it, and demonstrate the
   EIA-860 2022 MISO-to-Iowa state subset in Appendix A.
6. [`ba_scenario_metrics_generation.ipynb`](../data_flow/ba_scenario_metrics_generation.ipynb)
   — generate and validate the six hourly BA portfolios, then check a compact
   one-hour, all-six-portfolio `MISO_SUBREGION_SUM` proof against the packaged
   pooled output.
7. [`ba_stress_event_catalog.ipynb`](../data_flow/ba_stress_event_catalog.ipynb)
   — calculate percentile ranks, thresholds, risk hours, and stress events for
   SWPP, MISO_8910, and `MISO_SUBREGION_SUM`.
8. [`state_load_generation.ipynb`](../data_flow/state_load_generation.ipynb)
   — create raw Iowa load and the eight GCAM-scaled hourly load trajectories.

### `validation/`

1. [`all_ba_2023_load_forecast_validation.ipynb`](../validation/all_ba_2023_load_forecast_validation.ipynb)
   — validate 2023 BA load forecasts.
2. [`miso_subregion_load_forecast_validation.ipynb`](../validation/miso_subregion_load_forecast_validation.ipynb)
   — validate the MISO subregion forecasts.
3. [`miso_wind_solar_load_validation.ipynb`](../validation/miso_wind_solar_load_validation.ipynb)
   — compare January 2023 MISO actual and modeled wind, solar, and load using
   the EIA-860 2022 fleet and renewable-loss sensitivities.
4. [`state_historical_taiesm_validation.ipynb`](../validation/state_historical_taiesm_validation.ipynb)
   — compare Iowa historical and TAIESM weather, load, wind CF, and solar CF.

### `analysis/`

1. [`miso_load_duration_curve.ipynb`](../analysis/miso_load_duration_curve.ipynb)
   — aggregate six MISO subregions and compare actual and modeled 2023 load-duration curves.
2. [`pairwise_pooling_heatmap.ipynb`](../analysis/pairwise_pooling_heatmap.ipynb)
   — reproduce Figures 5–6.
3. [`ba_state_figure_10_11.ipynb`](../analysis/ba_state_figure_10_11.ipynb)
   — reproduce the BA and state versions of Figures 10–11.
4. [`plot_satellite_and_reanalysis.ipynb`](../analysis/plot_satellite_and_reanalysis.ipynb)
   — connect the February 2021 event to NASA and NOAA weather context.
5. [`state_seasonal_risk_hours.ipynb`](../analysis/state_seasonal_risk_hours.ipynb)
   — calculate Iowa seasonal risk hours for 2000–2099.

For a visual overview, open `process_flow.svg` and
`process_flow_notebooks_only.svg`. Notebook provenance is listed in
`notebook_source_map.csv`, with source-file checksums in
`source_notebook_sha256.csv`.

The notebooks are saved with compact embedded outputs so GitHub visitors can
review representative tables and figures without rerunning them. To reproduce
an output, open Jupyter with the working directory set to the notebook's
containing folder and use **Restart Kernel and Run All**. Notebook paths are
intentionally direct: `../data`, `../manifests`, and `../notebook_outputs`.
Scratch files under `notebook_outputs/` and generated category-level `outputs/`
folders are ignored by Git and are not part of the Zenodo data deposit.

The HSDS download, NASA/NOAA weather-context retrieval, and
site-level reV/PySAM reconstruction steps require network access and local
credentials or specialist dependencies.
The GitHub supporting inputs, Zenodo analysis-ready data, and compact embedded
outputs let reviewers inspect the downstream workflow without rerunning those
acquisition steps.

## Portfolio interpretation

Portfolio percentages are shares of combined wind-plus-solar **nameplate
capacity**, not shares of annual energy. For total capacity
`C_total`, hourly energy is

```text
E_t = C_total * (wind_share * wind_CF_t + solar_share * solar_CF_t) * 1 hour
```

For example, 75/25 assigns 75% of nameplate capacity to wind and 25% to solar;
hourly energy follows from the two hourly capacity factors. Figure 10/11 risk
thresholds use the 95th percentile calculated over all hours and all six mixes.
Risk hours are individual qualifying hours; event catalogs additionally apply
the documented event grouping and bridge rules.

## Release boundary

The historical archive covers all packaged BA and state products for 2007–2023.
The 2000–2099 TAIESM archive contains AECI, SWPP, the six MISO subregions,
`MISO_SUBREGION_SUM` pooled metrics, and all six Iowa state products. Other
TAIESM regions are intentionally distributed separately.

Before pushing notebook changes, run `python scripts/check_github_notebooks.py`.
It validates the canonical notebook set and scans notebook source and saved
outputs for credential-like text and personal paths. Credentials belong only in
the ignored local configuration files described by `configs/local.example.yaml`.
