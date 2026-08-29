# wxdata Inputs

This folder contains small source, provenance, and reference inputs used by the
wxdata workflows. Generated BA load, weather, capacity-factor, and net-load
outputs should be written under `C:/wxdata_local/wxdata`, not here.

## Folder Roles

| Folder | Role |
| --- | --- |
| `county_centroids/` | County population-weighted centroid and regrid inputs used for county weather provenance. |
| `county_mapping/` | County-to-balancing-authority service territory inputs. |
| `population/` | County population inputs used for weather aggregation weights. |
| `fips/` | State and county FIPS lookup tables. |
| `eia860/raw/` | Raw EIA-860 source workbooks. These are source inputs and can be bulky. |
| `eia860/filtered/` | Derived BA-level EIA-860 renewable site tables produced from the raw workbooks. |
| `regridded_points/eia860_2024_operable/` | Current runtime and paper-package renewable site-to-weather-grid mappings. |
| `regridded_points/eia860_2022_*` | Legacy/test/reference mappings that may still be used for testing and comparison. |
| `regridded_points/*proposed*` | Non-paper or future-use renewable mappings kept as reference material. |
| `miso_lrz/` | MISO local resource zone inputs used for subregion assignment. |
| `miso_subregions/` | Reviewed MISO subregion renewable mapping workbook. |
| `load_actuals/` | Reference actual-load inputs for validation notebooks and checks. |
| `verification/` | Reference publication-verification outputs. This is a future rename candidate because the files are reference outputs rather than primary inputs. |

## Notebook Companion Note

The GitHub notebook companion copies selected, reasonably sized
source/provenance inputs into `paper_data/data/source_inputs/`. The `inputs/`
folder remains the working repository area for source and reference files. The
large curated analysis datasets are distributed through Zenodo rather than
committed to GitHub.
