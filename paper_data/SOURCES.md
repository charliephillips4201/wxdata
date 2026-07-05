# Source Inventory

Use this file as the starting point for the Zenodo source/citation metadata and
the paper data-availability statement.

| Source | Use in package | Notes |
| --- | --- | --- |
| EIA-860 2024 | Operable wind/solar plant and generator records; nameplate capacity; plant locations. | Raw plant and generator workbooks are included in `data/source_inputs/eia860_2024_raw/`. |
| EIA-860 2022 | Validation-only MISO renewable capacity inputs for the 2022 CF comparison. | Compact derived MISO point files, the validation recreation config, site-weather H5 targets, site-CF H5 targets, weighted-CF targets, and a capacity manifest are included for `power_curve_site_cf_validation.ipynb`. |
| EIA-930 | Historical BA load and validation actuals. | Used by load validation notebooks and wxdata load workflows. |
| 2020 Census Redistricting Data P.L. 94-171 | Census block POP100 values for population-weighted county centroids. | Raw national block files are not archived; derived county centroid provenance and a real Arthur County example are included. |
| TIGER/Line 2020 Blocks, Block20 | Census block internal-point latitude and longitude. | Used with POP100 to compute county population-weighted centroids; the package includes a small Arthur County example input. |
| WTK | 2007-2014 wind resource and load-weather variables. | Accessed through HSDS/NREL data infrastructure. |
| BC-HRRR | 2015-2023 wind resource and load-weather variables. | Accessed through HSDS/NREL data infrastructure. |
| NSRDB | 2007-2023 solar resource and GHI variables. | Accessed through HSDS/NREL data infrastructure. |
| reV | Renewable capacity-factor simulation and aggregation workflow. | Used by wxdata weighted CF pipeline. |
| PySAM | SAM technology models for wind/solar generation. | Used by reV/wxdata CF simulation steps. |
| TELL | Load-model feature and forecast workflow. | Used by load forecast notebooks and wxdata load outputs. |
| GCAM-USA | Annual state electricity demand scenarios used to scale raw state load. | Packaged in `data/source_inputs/gcam_usa/`; state scaling uses rows where `param == "elecFinalBySecTWh"` and `region == "USA"`. |
| HSDS | Remote access layer for gridded weather/resource datasets. | Reconstruction notebooks use HSDS when notebook-local H5 outputs are absent, then compare reconstructed outputs to packaged archive targets. |
| Net-load loss assumptions | Scalar wind/solar loss assumptions applied during net-load scenario building. | Packaged in `data/source_inputs/net_load_loss_assumptions/`; reference weighted CF files remain no-scalar-loss profiles. |

Public release metadata should include the final wxdata git commit, package build
date, archive DOI, and license.
