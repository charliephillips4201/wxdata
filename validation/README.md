# wxdata Validation Scripts

Validation scripts compare files. They do not create the production dataset.

Use them after a production or preprocessing command has written candidate
outputs. Reports should go under `reports/validation/`, which is ignored by Git.

## Scripts

| Script | Question it answers |
| --- | --- |
| `inventory.py` | What inputs, migrated references, generated outputs, and stale reports exist right now? |
| `full_flow_manifest.py` | What full-flow validation jobs are planned, and what references will they be compared to? |
| `compare_manifest.py` | Compare all candidate/reference pairs listed in a run manifest. |
| `compare_csv.py` | Do two CSV files have the same schema, keys, and numeric values within tolerance? |
| `compare_h5.py` | Do two H5 files have the same datasets, shapes, and numeric values within tolerance? |

The CSV comparer is strict: candidate and reference files must use the same
current wxdata columns. It does not rename legacy columns or compare shared
subsets when schemas differ.

## Typical Checks

1. Recreated BA weather CSV vs migrated BA weather CSV.
2. Recreated load forecast CSV vs migrated load forecast CSV.
3. Redownloaded site-weather H5 vs migrated site-weather H5.
4. Site-CF H5 from migrated weather vs site-CF H5 from redownloaded weather.
5. Recreated BA weighted CF CSV vs migrated/reference BA weighted CF CSV.

## Full-Flow Validation Gates

Use these gates before launching an all-BA/all-year validation. The goal is to
catch path, naming, and reference problems before expensive CF or load runs.

### Reference Names

- `migrated/reference`: files copied from the older PIE workflow or already
  present under `C:\wxdata_local\wxdata`.
- `candidate`: files recreated by wxdata validation commands, normally under
  `C:\wxdata_local\wxdata_validation`.
- `accepted`: outputs you decide to treat as the new wxdata source of truth
  after review. Do not promote candidates to accepted outputs until the
  validation report is reviewed.

### Gate 1: Inventory

Run the inventory before computing anything. It should identify available
county-weather H5s, legacy county-weather CSVs, site-weather H5s, references,
and stale reports.

```powershell
python validation\inventory.py --repo-root . --local-data-root C:\wxdata_local\wxdata --output-dir reports\validation\full_flow_inventory
```

Stop here if expected inputs are missing or if files are going to the wrong
root.

### Gate 2: Planned-Run Manifest

Build the run ledger, then dry-run each production stage and review the planned
inputs and outputs:

```powershell
python validation\full_flow_manifest.py --county-config validation\configs\county_weather_bchrrr_nsrdb_validation.yaml --config validation\configs\miso_pilot_validation.yaml --config validation\configs\swpp_pilot_validation.yaml --redownload-config validation\configs\miso_site_weather_redownload.yaml --redownload-config validation\configs\swpp_site_weather_redownload.yaml --output-dir reports\validation\full_flow
```

This writes:

- `run_manifest.csv`: one row per planned job with candidate/reference paths.
- `result_summary_template.csv`: a starter table for comparison results.
- `expected_differences.csv`: known acceptable difference categories.
- `environment.txt`: Python and package versions for reproducibility.

After that, dry-run each stage:

1. `county-weather aggregate`
2. `load forecast`
3. `rev-cf compute`
4. `weighted-cf compute`
5. focused `site-weather download` redownload checks

Stop here if:

- a candidate would overwrite migrated/reference data;
- MISO direct output and MISO subregion outputs are mixed up;
- a Sup3rCC model/scenario/version is collapsed into the wrong source key;
- a required reference path is missing unexpectedly.

### Gate 3: Smoke Test

Before a full run, execute a small validation batch:

- MISO 2023 wind and solar.
- SWPP 2023 wind and solar.
- one Sup3rCC wind year and one Sup3rCC solar year when inputs exist.

Stop here if the smoke test finds a real operational bug.

### Gate 4: Full Load Validation

Run the load path in this order:

```text
county_weather H5 -> BA weather CSV -> BA load CSV
```

Compare recreated BA-weather CSVs and recreated load forecasts against migrated
references where those references exist.

### Gate 5: Full Renewables Validation

Run the renewable path in small batches so each long CF calculation releases
memory when its process exits:

```text
site weather H5 -> site CF H5 -> BA weighted CF CSV
```

Prefer separate invocations by BA/source/kind/year for long all-BA validation
runs. This is slower to launch but easier to monitor and less likely to suffer
from memory buildup.

### Gate 6: Difference Review

Classify every comparison as one of:

- exact match;
- precision-only difference;
- expected wxdata improvement;
- environment mismatch;
- missing reference;
- real bug.

Do not promote candidates until every difference has one of those labels.

To compare every candidate/reference pair that exists in the manifest:

```powershell
python validation\compare_manifest.py --manifest reports\validation\full_flow\run_manifest.csv --output reports\validation\full_flow\result_summary.csv --reports-dir reports\validation\full_flow\comparisons
```

### Tolerance Policy

- BA weather: exact or machine-precision numeric differences only.
- Site weather: weather arrays should match exactly for redownload tests.
- Wind CF: exact or tiny precision-only differences.
- Solar CF: treat known PIE-vs-current reV/PySAM differences as a documented
  environment mismatch unless weather, SAM config, or code inspection shows a
  real bug.
- Load: exact only when cleaned training load rows, BA-weather inputs, and model
  settings are identical.

### Promotion Rule

Validation outputs stay under `C:\wxdata_local\wxdata_validation` until accepted.
After review, the recreated wxdata outputs can become the new source-of-truth
dataset. Use the old PIE/migrated outputs as references only: exact matches are
ideal, but documented wxdata improvements such as better load outlier cleaning
or current reV/PySAM solar CF behavior can be accepted when the comparisons and
environment snapshot explain the difference. Validation scripts should compare
data; they should not silently replace the source-of-truth dataset.

## Validation Configs

`validation/configs/miso_pilot_validation.yaml` and
`validation/configs/swpp_pilot_validation.yaml` are small copies of the pilot
configs. They write recreated candidates under `C:\wxdata_local\wxdata_validation`
while reading the large migrated county-weather and site-weather H5 files from
`C:\wxdata_local\wxdata`.

`validation/configs/miso_site_weather_redownload.yaml` and
`validation/configs/swpp_site_weather_redownload.yaml` are only for the
redownload check. They write fresh site-weather H5 files under
`C:\wxdata_local\wxdata_validation` and do not point back to the migrated
site-weather folder.

For H5 comparisons against migrated PIE files, the comparer normalizes common
time formats and treats old extra metadata datasets such as `county_fips` and
`domain_flag` as warnings. Weather/CF datasets still have to match within the
requested tolerance.

That keeps the migrated reference outputs untouched while you compare:

- candidate: `C:\wxdata_local\wxdata_validation\...`
- reference: `C:\wxdata_local\wxdata\...`

## Command Pattern

Run the production command first, then compare the candidate file to the
reference file. Keep reports under `reports/validation/`.

```powershell
python validation\compare_csv.py --candidate C:\wxdata_local\wxdata\ba_weather\...\MISO_bchrrr_nsrdb_2023.csv --reference C:\wxdata_local\wxdata\reference\ba_weather\...\MISO_bchrrr_nsrdb_2023.csv --report reports\validation\ba_weather\MISO_2023.csv
python validation\compare_h5.py --candidate C:\wxdata_local\wxdata_validation\site_weather\...\MISO_wind_2023.h5 --reference C:\wxdata_local\wxdata\site_weather\...\MISO_wind_2023.h5 --report reports\validation\site_weather\MISO_wind_2023.csv
```

The `...` is intentional in these examples because the exact folder mirrors the
HSDS tree. Use the dry-run output to copy the full candidate path.

To redownload only solar site-weather for a validation check:

```powershell
python -m wxdata.cli site-weather download --config validation\configs\miso_site_weather_redownload.yaml --years 2023 --kind solar --execute
python validation\compare_h5.py --candidate C:\wxdata_local\wxdata_validation\site_weather\nsrdb\GOES\aggregated\v4.0.0\eia860_2024_operable\MISO_solar_2023.h5 --reference C:\wxdata_local\wxdata\site_weather\nsrdb\GOES\aggregated\v4.0.0\eia860_2024_operable\MISO_solar_2023.h5 --atol 1e-4 --report reports\validation\site_weather_redownload\MISO_solar_2023_compare.csv
```

The validation wind SAM JSON is `configs/sam/wind_gen_custom_losses_v1.json`.
