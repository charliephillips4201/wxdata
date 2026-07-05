# Paper Companion Data Package

This folder is the intended release layout for the paper companion dataset. The
generated CSVs are not committed to normal git history. Build them locally from
wxdata outputs, then attach the archive to a GitHub release and/or deposit it in
Zenodo.

The public archive is historical-only: 2007-2023 WTK, BC-HRRR, and NSRDB. It
does not include Sup3rCC/future-climate products or raw county HSDS H5 files.

## Build

First generate the authoritative 2007-2023 net-load scenario files:

```powershell
wxdata net-load build --config configs/net_load/all_bas_2007_2023.yaml --execute
```

Then inspect the package plan:

```powershell
python scripts/package_paper_dataset.py --config configs/net_load/all_bas_2007_2023.yaml
```

Add `--execute` to write packaged files, provenance inputs, checksums, and
manifests under `paper_data/`.

```powershell
python scripts/package_paper_dataset.py --config configs/net_load/all_bas_2007_2023.yaml --execute
```

The package build expects BA weather files to use the native HSDS-style schema:
`time_utc`, `temperature_2m`, `specifichumidity_2m`, `windspeed_10m`, `ghi`,
`relativehumidity_2m`, and `pressure_0m`. Files using older shorthand names such
as `temp`, `q`, `wind`, or `rh` should be regenerated before publication.

Then build the Zenodo upload bundles:

```powershell
python scripts/build_paper_release_archives.py --config configs/net_load/all_bas_2007_2023.yaml --output-dir ../wxdata_zenodo_release/paper_data_2007_2023 --overwrite
```

This writes one ZIP set for the configured bundle plus
`zip_checksums_sha256.csv` under
`../wxdata_zenodo_release/paper_data_2007_2023/`. Future-climate bundles use
the same packaging schema but should be built as separate local/private bundles
unless they are intentionally added to a public release.

State hourly products, when included in a bundle, are stored as Parquet files.
BA hourly products and manifests remain CSV.

## Layout

```text
paper_data/
  data/
    wtk_bchrrr_nsrdb_2007_2023/
      ba_load/
      ba_weather/
      ba_wind_cf/
      ba_solar_cf/
      ba_scenario_metrics/
      pooled_scenario_metrics/
      state_load/
      state_wind_cf/
      state_solar_cf/
      state_scenario_metrics/
      state_pooled_scenario_metrics/
    source_inputs/
      gcam_usa/
      eia860_2024_raw/
      eia860_2024_filtered/
      eia860_2024_regridded_points/
      eia860_2022_regridded_points/
      eia860_2022_validation_config/
      eia860_2022_validation_cf/
      eia860_2022_validation_site_weather_h5/
      eia860_2022_validation_site_cf_h5/
      county_weather_provenance/
      county_weather_validation_h5/
      net_load_loss_assumptions/
      sam_configs/
      load_actuals/
      load_actuals_cleaned_<year>/
      load_actuals_cleaned_inventory.csv
      renewable_actuals/
  manifests/
    dataset_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
    source_file_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
    checksums_sha256_wtk_bchrrr_nsrdb_2007_2023.csv
    package_validation_report_wtk_bchrrr_nsrdb_2007_2023.csv
    eia860_2024_operable_capacity_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
    ba_scenario_metric_metadata_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
    ba_scenario_metric_metadata_manifest_validation_wtk_bchrrr_nsrdb_2007_2023.csv
    pooled_region_capacity_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
    pooled_region_scenario_metric_metadata_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
    state_scenario_metric_metadata_manifest_<source_bundle>_<period>.csv
    state_load_scaling_manifest_<source_bundle>_<period>.csv
    state_pool_members_manifest_<source_bundle>_<period>.csv
    eia860_2022_operable_capacity_manifest.csv
  notebooks/
  DATA_DICTIONARY.md
  SCENARIO_DICTIONARY.md
  SOURCES.md
  paper_crosswalk.csv
```

## Notebook Guide

The notebooks are grouped by the paper data flow. See `notebooks/README.md` for
a fuller per-notebook guide, the operational and notebook-only process-flow
diagrams, the MISO subregion handling notes, and the BA coverage/type table.

## How To Run The Notebooks

After downloading from Zenodo, unzip the bundles so they merge into one
`paper_data/` folder. Open Jupyter from `paper_data/notebooks`; the public
notebooks expect to be run from that folder and read packaged inputs from
`../data/wtk_bchrrr_nsrdb_2007_2023` plus shared source inputs from
`../data/source_inputs`.

Most notebooks use packaged data only by default. Core offline notebooks require
`pandas`, `numpy`, `matplotlib`, `scipy`, `h5py`, `geopandas`, `openpyxl`, and
IPython/Jupyter. The reconstruction notebooks that stage HSDS or reV/PySAM
outputs first check for notebook-generated files under
`paper_data/notebook_outputs/`; if those files are absent, they regenerate them
and then compare the result with the archived package target. Those cells require
a configured `wxdata` environment, `h5pyd`, HSDS credentials, network access, and
for renewable CF generation, `NREL-reV`/PySAM. TELL execution cells may also
require `tell` and an EIA API key.

Notebook-generated scratch outputs are written under
`paper_data/notebook_outputs/wtk_bchrrr_nsrdb_2007_2023/` when notebooks are run
locally. These files are reproducible run products and are not part of the
Zenodo source-data bundles.

Load forecast pipeline:

1. `notebooks/county_weather_point_selection.ipynb` explains Census/TIGER
   population-weighted county centroids and nearest HSDS weather-point selection
   using a real Arthur County, Nebraska example, then checks that the result
   matches the packaged all-county centroid and grid-match tables.
2. `notebooks/county_hsds_download_and_ba_weather_aggregation.ipynb` shows how
   county weather points are staged as H5 files and population-weighted into BA
   weather, then checks the notebook reconstruction against the archived BA
   weather CSV for the same timestamps.
3. `notebooks/tell_load_forecast_data_flow.ipynb` shows the main TELL load
   forecast workflow for one selected BA, with MISO as the default example.
4. `notebooks/all_ba_2023_load_forecast_validation.ipynb` validates the archived
   2023 load forecasts for all included BAs against cleaned EIA-930 actual load.
5. `notebooks/miso_subregion_load_forecast_validation.ipynb` checks the
   MISO-specific direct total-MISO forecast against summed MISO subregions.

Wind/solar CF pipeline:

1. `notebooks/eia860_regridding_methodology.ipynb` shows the EIA-860 plant and
   generator merge, renewable filtering, BA filtering, and weather regridding.
2. `notebooks/power_curve_site_cf_validation.ipynb` shows the renewable site CF
   method and MISO worked validation. The validation uses 2022 EIA-860 capacity
   inputs for the 2022 actual-generation comparison, regenerates or reuses
   notebook-local site-weather/site-CF/weighted-CF outputs, and checks them
   against archived 2022 validation CF targets. The publication net-load
   scenarios use the 2024 EIA-860 fleet.

Net load and scenario pipeline:

1. `notebooks/ba_scenario_metrics_generation.ipynb` reconstructs a selected
   BA scenario-metrics table from packaged load, reference CF, loss
   assumptions, and capacity metadata. MISO is the default worked example, and a
   plotting appendix compares MISO scenario net load with 2022 EIA actuals.
2. `notebooks/pooled_region_scenario_metrics_generation.ipynb` builds
   pooled-region scenario metrics from packaged BA scenario-metrics inputs, with
   `MISO_SUBREGION_SUM` as the default packaged pooled example.
3. `notebooks/ba_stress_event_catalog.ipynb` builds BA stress event
   catalogs, then derives monthly event-count and risk-hour figures from those
   catalogs.
4. `notebooks/pairwise_pooling_heatmap.ipynb` reproduces pairwise pooling
   heatmaps for avoided shortfall energy and hours.
5. `notebooks/reference_ba_coalition_paths.ipynb` reproduces reference-BA
   coalition path plots, including the ERCOT path analysis.

All public notebook copies are written to run from the extracted Zenodo package.
Notebook-generated scratch outputs are written under
`paper_data/notebook_outputs/`, which is created when the notebooks run.

## Release Checklist

- Confirm the paper text and figure captions consistently describe the archived
  period as 2007-2023.
- Confirm public notebooks have no personal paths or credential-like text.
- Run the package script with `--execute`.
- Review `manifests/package_validation_report_wtk_bchrrr_nsrdb_2007_2023.csv`
  for failures.
- Build release ZIPs with
  `scripts/build_paper_release_archives.py --config configs/net_load/all_bas_2007_2023.yaml`.
- Verify `manifests/paper_crosswalk.csv` or `paper_crosswalk.csv` has no core
  result depending on unarchived 2024-2059 data.
- Upload the archive to Zenodo using CC-BY-4.0 and record the DOI in the paper.

## Provenance Highlights

County load weather points are documented in
`data/source_inputs/county_weather_provenance/`. The archive includes the
population-weighted county centroid table, source population and mapping inputs,
the Arthur County point-selection example inputs, source-specific nearest-grid
matches, and BA county population weights. Small validation H5 files for the
county HSDS notebook are archived under
`data/source_inputs/county_weather_validation_h5/`.

Renewable site provenance is documented in `data/source_inputs/eia860_2024_*`.
The archive includes the raw EIA-860 2024 plant and generator workbooks, filtered
BA renewable CSVs, historical WTK/BC-HRRR/NSRDB regridded point CSVs, and the
MISO subregion mapping workbook. The renewable CF validation notebook also uses
2022 validation-only MISO recreation config, site-weather H5, site-CF H5, and
weighted-CF CSV targets under `data/source_inputs/eia860_2022_validation_*`.

Wind and solar CF CSVs are no-scalar-loss reference resource-availability
profiles. Net-load loss assumptions are documented in
`data/source_inputs/net_load_loss_assumptions/`, and the net-load scenario files
store the CF after those assumptions have been applied during CF-to-MW
conversion. In short: weighted BA CF CSV = reference resource availability;
net-load build config = loss assumptions; net-load scenario output = CF after
losses + MW + net load.
