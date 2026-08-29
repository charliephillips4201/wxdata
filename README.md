# wxdata

`wxdata` is a config-driven workflow for building hourly BA-level load forecasts
and BA-level weighted wind/solar capacity factors.

The core data flow is:

```text
weather downloads -> BA load weather -> TELL load forecast
renewable site weather -> reV site CF -> BA weighted wind/solar CF
```

The final outputs are reusable hourly CSVs:

- BA load in MW.
- BA weighted wind capacity factor.
- BA weighted solar capacity factor.

Net-load scenario products are generated as analysis-ready BA-period files.
Risk-pooling graphics and avoided-shortfall figures are intentionally left to
paper methodology notebooks.

The target shape is:

1. Put run choices in config files under `configs/`.
2. Run commands through the `wxdata` CLI.
3. Keep code, configs, and docs in Git.
4. Keep raw data, HDF5 files, downloaded weather, and generated outputs out of
   Git.

## Current Status

This repository currently has executable adapters for:

- `src/wxdata/` - package code and CLI.
- `configs/national/county_weather.yaml` - shared national county-weather
  download config used by the load-weather flow.
- `configs/ba/miso_pilot.yaml` - paired pilot config for MISO, with
  explicit MISO subregion helpers enabled.
- `configs/ba/swpp_pilot.yaml` - paired pilot config for standalone
  SWPP, with no subregion behavior.
- `docs/` - data contract, pipeline, and getting-started notes.
- `preprocessing/` - small one-time preprocessing scripts for EIA-860 merge/regrid/compare
  checks that create the renewable point-mapping inputs.

The CLI now executes EIA-930 actual downloads and load-actual cleaning, HSDS
weather extraction, site-level reV CF, separate BA weighted wind/solar CF CSVs,
TELL load execution, and period-based net-load scenario products. The notebooks are still
the place where the paper methodology is shown step by step.
Real pilot execution still requires API keys plus valid regridded mappings, SAM
JSON files for reV/PySAM, and TELL weather/load training inputs.
MISO-specific behavior is opt-in through `load.miso_subregions: true` and
`renewables.miso_subregions: true`; ordinary BAs such as SWPP run directly from
their stock BA code. The pilot input CSVs are stored under `inputs/` so the
workflow does not depend on another local repository.

## Start Here

If you are new to the project, read these in order:

1. `docs/GETTING_STARTED.md` - install, local keys, and first dry runs.
2. `docs/MAINTAINER_GUIDE.md` - plain-English map of the pipeline and code.
3. `docs/TROUBLESHOOTING.md` - common failures and where to look.
4. `docs/DATA_CONTRACTS.md` - input/output filenames and columns.
5. `docs/BA_COVERAGE.md` - all-BA load and wind/solar coverage lists.

For EIA-860 renewable mapping preprocessing, read
`docs/EIA860_PREPROCESSING.md`.

## Tests

From the repo root:

```powershell
python -m pytest tests/test_wxdata_core.py -q
```

Check the installed runtime stack with:

```powershell
wxdata deps
```

## MISO and SWPP Pilot Dry Run

The pilot configs currently cover MISO and SWPP. Target years live in each BA
YAML file, so inspect the dry-run before executing. These commands print the
planned national county-weather download and BA-specific outputs without
downloading large data:

```powershell
wxdata county-weather download --config configs/national/county_weather.yaml
wxdata forecast run --config configs/ba/miso_pilot.yaml
wxdata forecast run --config configs/ba/swpp_pilot.yaml
```

County weather is a shared national input. Download it once with the weather
config, then use BA configs to aggregate it and produce BA-specific products.
Only uncommented entries in `configs/national/county_weather.yaml` are active;
the commented entries are the source menu.

Run the national county-weather download plan with:

```powershell
wxdata county-weather download --config configs/national/county_weather.yaml
```

Run individual MISO BA stage plans with:

```powershell
wxdata data download-actuals --config configs/ba/miso_pilot.yaml
wxdata data clean-actuals --config configs/ba/miso_pilot.yaml --kind load
wxdata county-weather aggregate --config configs/ba/miso_pilot.yaml
wxdata site-weather download --config configs/ba/miso_pilot.yaml
wxdata rev-cf compute --config configs/ba/miso_pilot.yaml
wxdata weighted-cf compute --config configs/ba/miso_pilot.yaml
wxdata load forecast --config configs/ba/miso_pilot.yaml
```

## Net-Load Scenario Outputs

Net-load outputs are hourly CSVs, but they are organized as **BA-period files**
because percentile thresholds, residual shortfall, and pooling metrics are
defined over the full analysis period. Historical paper-methodology examples use
`2007-2023` as one continuous period.

The default historical net-load config is:

```powershell
wxdata net-load build --config configs/net_load/all_bas_2007_2023.yaml
```

Add `--execute` to write files. A historical output case is organized like:

```text
C:/wxdata_local/wxdata/scenario_metrics/
  mixed/
    wtk_bchrrr_nsrdb/
      eia860_2024_operable/
        standard_no_losses/
          MISO_wtk_bchrrr_nsrdb_2007_2023_scenario_metrics.csv
          scenario_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
          scenario_metrics_build_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
```

Sup3rCC outputs preserve the Sup3rCC model/version folder and include `sup3rcc`
in the filename source label. The `analysis_period` label is derived from
`source_bundle`, `start_year`, and `end_year`. The `renewable_model_case` folder
is a concise config label such as `standard_no_losses`; the exact wind CF
dataset, solar CF dataset, and SAM JSON files are written to package manifests
and the GitHub supporting-input inventory. Optional `ba_losses` entries in the net-load
config override the global wind/solar scalar-loss percentages for specific BAs.

Hourly CSVs intentionally omit file-level and scenario-level metadata to reduce
size. Installed capacities, scenario shares, and applied loss percentages live
in the scenario manifest beside the hourly files. Source/model/loss provenance
lives in the build manifest beside the hourly files. The weighted BA wind/solar
CF CSVs are reference resource-availability profiles. The `wind_cf` and
`solar_cf` columns in net-load scenario outputs are the effective CFs used in
net-load generation; if scalar losses are configured, those losses have already
been applied.

Companion notebooks are paper methodology exhibits, not replacements for
production commands. They read generated `wxdata` outputs, show the equations
plainly, and calculate percentiles, isolated risk, pairwise pooling, and anchor
paths directly from hourly net-load files. Percentile thresholds are calculated
over the full period first; annual summaries are calculated afterward.

## GitHub Notebook Companion

The canonical public route contains 17 editable notebooks under
`paper_data/data_flow/`, `paper_data/validation/`, and `paper_data/analysis/`.
GitHub also carries the small supporting inputs and metadata required by those
notebooks. The two large hourly datasets remain in the Zenodo data release at
[10.5281/zenodo.21844870](https://doi.org/10.5281/zenodo.21844870) and are
extracted into the Git-ignored `paper_data/data/` directory after cloning.

Start with [`paper_data/documentation/START_HERE.md`](paper_data/documentation/START_HERE.md),
then consult the per-notebook input map in
[`paper_data/documentation/NOTEBOOK_INPUTS.md`](paper_data/documentation/NOTEBOOK_INPUTS.md).
Before committing notebook changes, run:

```powershell
python scripts/check_github_notebooks.py
```

After extracting both Zenodo archives, add `--require-data` to verify the full
runnable layout. Generated notebook-output directories, HDF5 acquisition
caches, and the extracted Zenodo data are intentionally ignored by Git.

## Paper Dataset Package

After the 2007-2023 load, BA weather, weighted CF, and net-load products exist
locally, build the companion data package with:

```powershell
python scripts/package_paper_dataset.py --config configs/net_load/all_bas_2007_2023.yaml
```

Add `--execute` to write the package under `paper_data/`. The packager uses the
clean net-load build/config as the BA authority and
creates one BA-period file per product for load, BA weather, wind CF, solar CF,
and net-load scenarios. Pooled-region products, such as `MISO_SUBREGION_SUM`,
are built by the pool command and packaged separately from BA scenario metrics.
The packager also packages paper provenance inputs, including raw EIA-860 2024
workbooks, filtered/regridded EIA-860 renewable inputs, county weather
provenance tables, no-scalar-loss SAM configs, net-load loss assumptions,
validation-only 2022 MISO renewable inputs, and source citations.

```text
paper_data/data/wtk_bchrrr_nsrdb_2007_2023/ba_load/
paper_data/data/wtk_bchrrr_nsrdb_2007_2023/ba_weather/
paper_data/data/wtk_bchrrr_nsrdb_2007_2023/ba_wind_cf/
paper_data/data/wtk_bchrrr_nsrdb_2007_2023/ba_solar_cf/
paper_data/data/wtk_bchrrr_nsrdb_2007_2023/ba_scenario_metrics/
paper_data/data/wtk_bchrrr_nsrdb_2007_2023/pooled_scenario_metrics/
paper_data/data/source_inputs/
paper_data/manifests/dataset_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
paper_data/manifests/source_file_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
paper_data/manifests/checksums_sha256_wtk_bchrrr_nsrdb_2007_2023.csv
paper_data/manifests/package_validation_report_wtk_bchrrr_nsrdb_2007_2023.csv
paper_data/manifests/eia860_2024_operable_capacity_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
paper_data/manifests/pooled_region_capacity_manifest_wtk_bchrrr_nsrdb_2007_2023.csv
paper_data/manifests/eia860_2022_operable_capacity_manifest.csv
```

Generated package CSVs and manifest CSVs are ignored by git so large paper
data do not enter normal repository history. Archive the completed package as
a release asset or data-deposit artifact, and keep the scripts/notebooks in
git as the reproducible methodology record. The release-facing package guide is
`paper_data/README.md`; the GitHub/Zenodo release checklist is
`docs/PAPER_DATA_RELEASE.md`.

For local-only API keys, copy the template once and paste your keys into the
ignored file:

```powershell
Copy-Item configs\local.example.yaml configs\local.yaml
notepad configs\local.yaml
```

Run executable stages one at a time with `--execute`:

```powershell
wxdata county-weather download --config configs/national/county_weather.yaml --execute
wxdata data download-actuals --config configs/ba/miso_pilot.yaml --execute
wxdata data clean-actuals --config configs/ba/miso_pilot.yaml --kind load --execute
wxdata county-weather aggregate --config configs/ba/miso_pilot.yaml --execute
wxdata site-weather download --config configs/ba/miso_pilot.yaml --execute
wxdata rev-cf compute --config configs/ba/miso_pilot.yaml --execute
wxdata weighted-cf compute --config configs/ba/miso_pilot.yaml --execute
wxdata load forecast --config configs/ba/miso_pilot.yaml --execute
wxdata plots publication-verification --config configs/ba/miso_pilot.yaml --input-source wxdata --compare-dir inputs\verification\publication\miso
```

Use `configs/ba/swpp_pilot.yaml` for the same stage sequence when testing
SWPP. The full pilot commands stay dry-run until `dry_run: false` is set or
`--execute` is passed.

## Full Environment

Create the intended environment with:

```powershell
conda env create -f environment.yml
conda activate wxdata
pip install -e .[dev]
```

Store secrets in ignored local config or environment variables, not tracked code:

```yaml
# configs/local.yaml
api_keys:
  eia: "..."
  hsds: "..."
hsds:
  profile: public  # change to private for http://localhost:5101
```

## Maintainer Notes

Before a public release, choose a license, add citation guidance for TELL, reV,
EIA, and NREL HSDS data, and confirm that no local secrets or generated HDF5
files are tracked by Git.

The fastest way to understand or debug the project is:

1. Read the relevant manifest under `C:/wxdata_local/wxdata/manifests`.
2. Check output naming in `src/wxdata/artifacts.py`.
3. Check command routing in `src/wxdata/cli.py`.
4. Use `docs/TROUBLESHOOTING.md` before editing code.
