# wxdata Troubleshooting

Start with the manifest for the failed stage. Manifests are written under:

```text
{local_data_root}/manifests
```

Each row has a `status` and usually an `error` column. The path in that row is
the first thing to check.

## Common Problems

| Symptom | Likely cause | What to check |
| --- | --- | --- |
| `HSDS API key is not set` | Public HSDS needs a key. | `configs/local.yaml` has `api_keys.hsds`, or `HSDS_API_KEY` is set. |
| Connection errors or many 503s from HSDS | HSDS endpoint is busy or wrong profile is selected. | Try `--hsds-profile local` if a local HSDS server is running, or lower chunk size in config. |
| `Missing county centroid regrid CSV` | Load weather has no county-to-gid input. | `inputs/county_centroids/county_population_centroids_regridded.csv`. |
| `Missing county mapping` | BA has no county service territory rows. | `inputs/county_mapping/ba_service_territory_2019.csv`, `BA_Code`, and `County_FIPS`. |
| `Missing regridded mapping` | Renewable site weather cannot find `{BA_CODE}_{source}.csv`. | `inputs/regridded_points/{generator_set}/`. Run EIA-860 preprocessing if needed. |
| Missing MISO subregion labels | MISO renewable subregions are enabled but the reviewed spreadsheet is missing BA-code assignments. | Check `inputs/miso_subregions/{generator_set}_miso_subregions.xlsx`; blank `ba_code` or `ba_number` values can be filled manually. |
| `no_sites` in a manifest | The BA/source exists but has no installed sites. | This can be valid. Empty CSV/H5 files are intentional for no-site cases. |
| `Missing SAM config` | reV cannot find the wind or solar SAM JSON. | `configs/sam/` or `renewables.wind_sam_file` / `renewables.solar_sam_file`. |
| `Weather H5 does not contain wind_cf/solar_cf` | Site weather was downloaded, but CF still needs reV/PySAM. | Provide the SAM configs under `configs/sam/` or set `renewables.wind_sam_file` / `renewables.solar_sam_file`. |
| `Missing TELL weather forcing` | Load forecast ran before BA weather aggregation. | Run `county-weather aggregate` first. |
| TELL drops predictors | A predictor is constant or all missing in the training window. | Check the printed dropped predictor list and the staged `*_x_variables.txt`. |
| Verification says missing reference | `--compare-dir` points to the wrong copied reference folder. | Use `inputs/verification/publication/{region}` or update the command. |
| Verification values are in the wrong units | Weighted CF outputs are CF, but verification converts them to MW. | Check `publication_verification.py` and the EIA-860 nameplate mapping. |

## Stage-Specific Checks

### `wxdata county-weather download`

This downloads all counties for each source/year into one H5 file per HSDS
source/year. It uses `configs/national/county_weather.yaml`, not a BA run config,
and does not write BA-level weather.

Check:

- HSDS profile and API key.
- County centroid gid columns such as `bchrrr_gid`, `nsrdb_gid`, or `sup3rcc_gid`.
- `county_weather.sources` lists the source and `years` or `year_range`.
- A source entry may set `hsds_profile: public` or `hsds_profile: private`.
- `weather.gid_chunk_size` if reads are too large or slow.

### `wxdata county-weather aggregate`

This turns all-county H5 files into one BA-level TELL weather CSV.

Check:

- The county H5 files exist under `{local_data_root}/county_weather`.
- County mapping rows exist for the BA or MISO subregion.
- Population weights exist, or understand that the code falls back to equal
  county weights if the population file is absent.

### `wxdata site-weather download`

This downloads renewable site weather for each BA, technology, source, and
target year. For MISO, site-weather H5 files are total MISO files; subregions
are stored as metadata and used later for BA-level CF CSVs.

Check:

- Regridded point CSV exists for the BA and source.
- Empty no-site mappings are okay.
- MISO BA-code assignments come from the reviewed spreadsheet under `inputs/miso_subregions/`.

### `wxdata rev-cf compute`

This computes site-level capacity factors from site weather.

Check:

- SAM JSON files exist.
- reV and PySAM dependencies import correctly with `wxdata deps`.
- Weather H5 files contain required variables.

### `wxdata weighted-cf compute`

This writes BA-level weighted CF CSVs.

Check:

- Site CF H5 files exist.
- `nameplate_mw` exists in the H5 file.
- The output columns should be `time_utc,wind_cf` or `time_utc,solar_cf`, not MW.

### `wxdata load forecast`

This builds TELL input files, trains, predicts, and writes BA load CSVs.

Check:

- BA weather CSVs exist.
- Load history exists under `inputs/load_actuals`.
- For MISO, each subregion has a load history CSV.
- `load.tell_training_years` are covered by `forecast_cases`.

## When To Edit Code

Before editing code, ask which layer failed:

| Layer | Most likely file |
| --- | --- |
| Command does not exist or routes to wrong stage | `src/wxdata/cli.py` |
| Output name/path is wrong | `src/wxdata/artifacts.py` |
| YAML setting is not read correctly | `src/wxdata/config.py` or `src/wxdata/load_settings.py` |
| HSDS path/model year is wrong | `src/wxdata/resource_registry.py` |
| MISO subregion behavior is wrong | `src/wxdata/eia860.py`, `src/wxdata/site_weather.py`, or `src/wxdata/load.py` |
| TELL behavior is wrong | `src/wxdata/load.py` |
| Verification plot/parity is wrong | `src/wxdata/publication_verification.py` |

## Last Resort Reset

Do not delete source inputs first. Generated outputs are safer to recreate than
`inputs/`.

Safe-to-recreate generated folders usually live under:

```text
C:/wxdata_local/wxdata
```

Checked inputs that should be handled carefully live under:

```text
inputs/
```
