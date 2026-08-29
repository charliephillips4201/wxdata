# Source Inventory

Use this file as the source and citation inventory for the GitHub notebook
companion and for the paper data-availability statement. The small inputs
listed below support notebook reproducibility on GitHub; the curated analysis
datasets are distributed separately through Zenodo.

| Source | Use in package | Notes |
| --- | --- | --- |
| EIA-860 2024 | Operable wind/solar plant and generator records; nameplate capacity; plant locations. | Raw plant and generator workbooks are included with the GitHub notebook inputs in `data/source_inputs/eia860_2024_raw/`. |
| EIA-860 2022 | Validation-only MISO renewable capacity inputs for the 2022 reconstruction and January 2023 loss-sensitivity comparison. | Compact derived MISO point files, validation recreation inputs, weighted-CF targets, and the capacity manifest support `site_cf_generation_ba_weighting_validation.ipynb` and `miso_wind_solar_load_validation.ipynb`. |
| EIA-930 | Historical BA load and validation actuals. | Used for load validation and the January 2023 MISO actual-versus-modeled wind, solar, and load comparison. |
| 2020 Census Redistricting Data P.L. 94-171 | Census block POP100 values for population-weighted county centroids. | Raw national block files are not archived; derived county centroid provenance and a real Arthur County example are included. |
| TIGER/Line 2020 Blocks, Block20 | Census block internal-point latitude and longitude. | Used with POP100 to compute county population-weighted centroids; the package includes a small Arthur County example input. |
| WTK | 2007-2014 wind resource and load-weather variables. | Accessed through HSDS/NREL data infrastructure. |
| BC-HRRR | 2015-2023 wind resource and load-weather variables. | Accessed through HSDS/NREL data infrastructure. |
| NSRDB | 2007-2023 solar resource and GHI variables. | Accessed through HSDS/NREL data infrastructure. |
| reV | Renewable capacity-factor simulation and aggregation workflow. | Used by wxdata weighted CF pipeline. |
| PySAM | SAM technology models for wind/solar generation. | Used by reV/wxdata CF simulation steps. |
| TELL | Load-model feature and forecast workflow. | Used by load forecast notebooks and wxdata load outputs. |
| GCAM-USA | Annual state electricity demand scenarios used to scale raw state load. | Included with the GitHub notebook inputs in `data/source_inputs/gcam_usa/`; state scaling uses rows where `param == "elecFinalBySecTWh"` and `region == "USA"`. |
| TaiESM1 / Sup3rCC | 2000–2099 hourly climate-adjusted weather/resource inputs for the selected future BA and Iowa products. | The Zenodo record contains the approved subset; the complete TaiESM1 collection is a separate related resource. |
| HSDS | Remote access layer for gridded weather/resource datasets. | Reconstruction notebooks use HSDS when notebook-local H5 outputs are absent, then compare reconstructed outputs to packaged archive targets. |
| Net-load loss assumptions | Scalar wind/solar loss assumptions applied during net-load scenario building. | Included with the GitHub notebook inputs in `data/source_inputs/net_load_loss_assumptions/`; reference weighted CF files remain no-scalar-loss profiles. |

Redistributed source inputs retain their upstream provenance and terms; see
`data/source_inputs/README.md`. Zenodo release metadata should separately list
the final wxdata Git commit, build date, archive DOI, and data license.
