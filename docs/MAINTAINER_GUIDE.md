# wxdata Maintainer Guide

This guide is for the person who has to explain, debug, or extend `wxdata`.
It is written from the maintainer's point of view, not from the code's point
of view.

## One-Sentence Purpose

`wxdata` downloads shared national county weather and BA-specific renewable
weather, turns them into BA-level load forecasts and BA-level weighted
wind/solar capacity factors, and leaves scenario MW and net-load calculations
to notebooks.

## What The Repo Does Not Do

- It does not calculate final net load scenarios.
- It does not choose future wind/solar capacity mixes.
- It does not keep large HDF5 weather files in Git.
- It does not hide all domain assumptions. MISO subregions, EIA-860 status,
  TELL settings, and Sup3rCC model years still need to be understood.

## Mental Model

There are two kinds of files:

| Kind | Location | Meaning |
| --- | --- | --- |
| Small reusable inputs | `inputs/` | CSVs and shapefile inputs that define counties, load history, and renewable plant-to-grid mappings. |
| Generated data products | `C:/wxdata_local/wxdata` by default | Downloaded weather, BA CSVs, manifests, TELL work files, models, and plots. |

There are also two kinds of scripts:

| Kind | Location | When used |
| --- | --- | --- |
| One-time preprocessing | `preprocessing/` | Rebuild renewable EIA-860 regridded point CSVs. |
| Normal pipeline code | `src/wxdata/` | Used by the `wxdata` command line interface. |
| Validation checks | `validation/` | Compare candidate outputs against migrated/reference outputs. |

## Pipeline Stages

Run stages in this order when doing a real data build.

| Step | Command | Main input | Main output |
| --- | --- | --- | --- |
| 0 | `python preprocessing/run_eia860_preprocess.py ...` | Raw EIA-860 workbooks and HSDS metadata | `inputs/regridded_points/...` after you promote checked staged files |
| 1 | `wxdata county-weather download --config configs/national/county_weather.yaml` | county centroids and HSDS | shared all-county weather H5 files |
| 2 | `wxdata data download-actuals` | EIA-930 API | `actuals/eia930/{BA_CODE}_{kind}_{year}.csv` |
| 3 | `wxdata data clean-actuals --kind load` | raw EIA-930 load CSVs | `actuals/eia930/{BA_CODE}_cleaned_load_{year}.csv` |
| 4 | `wxdata county-weather aggregate` | all-county weather H5 files | BA-level TELL weather CSVs |
| 5 | `wxdata site-weather download` | renewable regridded point CSVs and HSDS | site-level wind/solar weather H5 files |
| 6 | `wxdata rev-cf compute` | site weather H5 files and SAM JSON | site-level wind/solar CF H5 files |
| 7 | `wxdata weighted-cf compute` | site CF H5 files and nameplate weights | BA weighted wind CF and solar CF CSVs |
| 8 | `wxdata load forecast` | BA weather CSVs and load history | BA load forecast CSVs |
| 9 | `wxdata plots publication-verification` | wxdata outputs and copied reference plots | verification plots and optional parity report |

The three final analysis inputs are:

| Product | Units | Path pattern |
| --- | --- | --- |
| Load | MW | `{local_data_root}/ba_load/{hsds_relative_parent\|mixed/source_label}/{BA_CODE}_{load_source}_{year}.csv` |
| Wind | capacity factor | `{local_data_root}/ba_cf/{hsds_relative_parent}/{generator_set}/{cf_dataset}/{BA_CODE}_wind_{wind_source}_{year}.csv` |
| Solar | capacity factor | `{local_data_root}/ba_cf/{hsds_relative_parent}/{generator_set}/{cf_dataset}/{BA_CODE}_solar_{solar_source}_{year}.csv` |

## File Map

Read this table before opening code.

| File | Maintainer meaning |
| --- | --- |
| `src/wxdata/cli.py` | Defines the command tree. Start here when asking "what command runs this?" |
| `src/wxdata/config.py` | Reads YAML run configs and resolves paths. |
| `src/wxdata/artifacts.py` | Central filename and folder rules. Check this before changing output names. |
| `src/wxdata/resource_registry.py` | HSDS source paths and Sup3rCC model labels/year ranges. |
| `src/wxdata/secrets.py` | Reads ignored local API keys and environment variables. |
| `src/wxdata/hsds.py` | Shared HSDS open/read/retry helpers. |
| `src/wxdata/eia.py` | Downloads EIA-930 actual load, wind, and solar. |
| `src/wxdata/county_weather.py` | Downloads all-county load-weather H5 files. |
| `src/wxdata/ba_weather.py` | Aggregates county weather H5 files to BA-level weather CSVs. |
| `src/wxdata/site_weather.py` | Downloads site-level wind/solar weather H5 files. |
| `src/wxdata/rev_cf.py` | Computes site-level wind/solar CF with reV/PySAM. |
| `src/wxdata/weighted_cf.py` | Weights site CF by EIA-860 nameplate and writes BA CF CSVs. |
| `src/wxdata/load.py` | Cleans EIA-930 load actuals, builds TELL inputs, trains/predicts load, and handles MISO subregions. |
| `src/wxdata/load_settings.py` | Central load/TELL setting helpers. |
| `src/wxdata/publication_verification.py` | Reads wxdata/reference outputs and writes parity plots. |
| `preprocessing/merge_eia860.py` | Raw EIA-860 plant/generator workbooks to filtered BA CSVs. |
| `preprocessing/regrid_eia860.py` | Filtered EIA-860 BA CSVs to HSDS gid mappings. |
| `preprocessing/compare_regridded.py` | Staged regridded CSVs to comparison report. |
| `preprocessing/build_miso_subregion_mapping.py` | MISO Market shapefile plus total MISO regridded points to reviewed subregion spreadsheet. |
| `preprocessing/run_eia860_preprocess.py` | Convenience wrapper for the three preprocessing scripts. |
| `validation/` | Isolated parity scripts. These compare files and do not create production data. |

## Rules Worth Remembering

- Weighted wind and solar outputs are capacity factors, not MW.
- Publication verification is the only place that converts weighted CF to MW,
  because it is comparing against MW reference plots.
- MISO subregions are opt-in config behavior. They are not the default BA path.
- The pipeline writes direct total MISO outputs and direct MISO subregion
  outputs. Summing the six MISO subregions is reserved for notebooks or
  validation, not saved as a production data product.
- Only total MISO regridded input files should have starter `miso_lrz`.
- MISO renewable subregions are read from
  `inputs/miso_subregions/{generator_set}_miso_subregions.xlsx`. The shapefile
  creates the first pass, but the reviewed spreadsheet is the runtime truth for
  `miso_lrz`, `ba_code`, and `ba_number`.
- Sup3rCC year ranges live in run configs and the source registry, not in
  hard-coded pipeline assumptions.
- County weather is downloaded once per HSDS source/year for all counties from
  `configs/national/county_weather.yaml`. BA filtering happens later in
  `county-weather aggregate`.
- `configs/national/county_weather.yaml` is also the source menu. Entries may
  set their own `hsds_profile` if public/private HSDS routing differs by source
  or year span.
- Renewable site weather and site CF are scoped by BA. MISO uses aggregate
  `MISO` H5 files first; renewable subregion CSVs are derived later from the
  total MISO H5 metadata and the reviewed MISO subregion spreadsheet.
- `inputs/` contains small reusable inputs. `local_data_root` contains generated
  and downloaded products.
- Large hourly H5 arrays are intentionally `float32`, while coordinate metadata
  stays `float64` and final BA CSVs use normal pandas precision. See
  `docs/DATA_CONTRACTS.md` before changing numeric precision.

## How To Extend The Repo

### Add a New BA

1. Add or confirm `inputs/load_actuals/{BA_CODE}_hourly_load.csv`.
2. Confirm county mapping rows exist in `inputs/county_mapping/ba_service_territory_2019.csv`.
3. Add renewable mappings under `inputs/regridded_points/{generator_set}/`.
4. Copy an existing run config and change `region_code`.
5. Run a dry-run command such as `wxdata forecast run --config ...`.

### Add a Sup3rCC Model

1. Confirm the HSDS path and year range.
2. Add one `Sup3rccModelSpec` in `src/wxdata/resource_registry.py`.
3. Regenerate `docs/weather_source_reference.csv` with `wxdata data sources`.
4. Add county-weather years to `configs/national/county_weather.yaml` if load
   weather needs that model.
5. Add a run-config `forecast_cases` entry with the correct BA output years.
6. Rebuild renewable regridded mappings if the grid is new.

### Change Output Filenames

1. Start in `src/wxdata/artifacts.py`.
2. Update tests that assert output paths.
3. Update `docs/DATA_CONTRACTS.md`.
4. Run tests before generating large data.

### Debug a Failed Stage

1. Open the manifest written by that stage under `{local_data_root}/manifests`.
2. Read the row with `status == error`.
3. Use `docs/TROUBLESHOOTING.md` to map the error to the likely input or module.

## Before Public GitHub Release

Do these before advertising the repo as reusable:

- Choose and add a `LICENSE`.
- Add citation guidance for TELL, reV, NREL HSDS data, EIA, and any publication
  that should be cited.
- Make sure `configs/local.yaml` and all API keys are ignored.
- Keep raw workbooks, HDF5 files, and generated outputs out of Git.
- Add one tiny no-network smoke example or clearly state that tests use fixtures.
- Run `python -m pytest tests/test_wxdata_core.py -q`.
- Run `ruff check src tests preprocessing`.
- Read `docs/GETTING_STARTED.md` and `docs/EIA860_PREPROCESSING.md` from top
  to bottom and make sure each command still works or is clearly marked as
  requiring external data.
