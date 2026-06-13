# Paper Data Release Guide

This guide freezes the `wxdata` code/methods release and prepares the 2007-2023
paper companion dataset for Zenodo.

## Local Preflight

Regenerate the package if any upstream data changed:

```powershell
& 'C:\Users\charl\miniconda3\Scripts\conda.exe' run --no-capture-output -n wxdata wxdata net-load build --config configs\net_load\all_bas_2007_2023.yaml --execute
& 'C:\Users\charl\miniconda3\Scripts\conda.exe' run --no-capture-output -n wxdata python scripts\package_paper_dataset.py --config configs\net_load\all_bas_2007_2023.yaml --execute
```

Expected package QA:

- `package_validation_report.csv`: 0 fail, 0 warn.
- `source_file_manifest.csv`: all `source_exists=True`.
- `checksums_sha256.csv`: 498 rows.

## Build Zenodo ZIP Bundles

```powershell
& 'C:\Users\charl\miniconda3\Scripts\conda.exe' run --no-capture-output -n wxdata python scripts\build_paper_release_archives.py --output-dir ..\wxdata_zenodo_release\paper_data_2007_2023 --overwrite
```

The command writes `..\wxdata_zenodo_release\paper_data_2007_2023\` with:

- `wxdata_paper_docs_manifests_notebooks_2007_2023.zip`
- `ba_load_2007_2023.zip`
- `ba_weather_2007_2023.zip`
- `ba_wind_cf_2007_2023.zip`
- `ba_solar_cf_2007_2023.zip`
- `ba_net_load_scenarios_2007_2023.zip`
- `source_inputs_and_provenance_2007_2023.zip`
- `zip_checksums_sha256.csv`
- `release_validation_report.csv`

Upload the seven ZIP files and `zip_checksums_sha256.csv` to Zenodo. Upload
`release_validation_report.csv` too if you want the archive-level smoke-test
summary visible next to the ZIP checksums.

## GitHub Release

Use `wxdata` as the code/methods repository. Before publishing:

- Ensure the real GitHub remote is configured.
- Commit source code, configs, scripts, notebooks, docs, `paper_data/*.md`,
  `paper_data/paper_crosswalk.csv`, and `paper_data/notebooks/`.
- Do not commit `paper_data/data/`, generated manifest CSVs, release ZIPs, raw
  EIA-860 workbooks, or bulky generated outputs.
- Tag the release as `paper-data-v1.0.0`.

Suggested GitHub release title:

```text
wxdata paper companion release, 2007-2023
```

Suggested GitHub release notes:

```text
Code and notebook snapshot for the wxdata paper companion dataset.

Dataset period: 2007-2023
Primary config: configs/net_load/all_bas_2007_2023.yaml
Historical sources: WTK, BC-HRRR, NSRDB
Package QA: 1,449 pass; 0 fail; 0 warn

Large data ZIP bundles are archived on Zenodo:
Dataset DOI: TODO

This GitHub release is the code/methods snapshot associated with that dataset.
```

## Zenodo Dataset Metadata

Recommended fields:

- Resource type: Dataset
- Title: `wxdata paper companion dataset: BA load, weather, renewable CF, and net-load scenarios, 2007-2023`
- License: CC-BY-4.0
- Creators: `Phillips, Charlie`
- Version: `paper-data-v1.0.0`
- Keywords: `load forecasting`, `net load`, `wind capacity factor`, `solar capacity factor`, `balancing authority`, `weather data`
- Related identifiers:
  - GitHub release URL: `isSupplementedBy` or `isCompiledBy`
  - Paper DOI, once available: `isSupplementTo`
  - Software DOI, if Zenodo-GitHub is enabled: `isSupplementedBy`

Suggested description:

```text
Historical 2007-2023 companion dataset for the wxdata paper. The archive
contains balancing-authority load, BA weather, wind capacity-factor, solar
capacity-factor, and net-load scenario CSVs; EIA-860 2024 source/provenance
inputs; county weather centroid/regrid provenance; notebooks; data
dictionaries; scenario documentation; source citations; checksums; and package
validation reports. The archive excludes future-climate/Sup3rCC outputs and
raw county HSDS H5 files.
```
