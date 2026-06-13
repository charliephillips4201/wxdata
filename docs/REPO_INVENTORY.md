# wxdata Repository Inventory

## Operational Code

- `src/wxdata/` contains the installed Python package and CLI-backed pipeline stages.
- `configs/` contains dry-run default configs for operational runs.
- `preprocessing/` contains reproducible EIA-860 rebuild steps for renewable point mappings.
- `validation/` contains strict candidate/reference comparison tools.
- `scripts/package_paper_dataset.py` and `scripts/build_paper_release_archives.py` build paper-facing artifacts from operational outputs.

## Paper Methods

- `paper_data/notebooks/` is the only tracked notebook authority.
- `paper_data/README.md`, `SOURCES.md`, `SCENARIO_DICTIONARY.md`, and `DATA_DICTIONARY.md` document the paper package.

## Repository Inputs

- `inputs/` tracks small reusable CSV/XLSX inputs such as county mappings, population tables, packaged TELL load histories, EIA-860 regridded point mappings, and reviewed MISO subregion maps.
- Raw EIA-860 workbooks, HDF5 files, generated reports, releases, notebook outputs, and local data products stay outside Git or under ignored paths.

## Hygiene Rules

- Normal data-building commands write to `C:/wxdata_local/wxdata` by default.
- Generated workspace paths are ignored: `reports`, `release`, `validation_outputs`, root `notebooks`, and `paper_data/notebook_outputs`.
- Run `python scripts/audit_repo_hygiene.py` before committing cleanup-sensitive changes.
