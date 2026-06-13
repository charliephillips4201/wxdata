# Contributing

## Operational Rules

- Put reusable behavior behind the `wxdata` CLI and package code under `src/wxdata`.
- Keep one-time data rebuild logic in `preprocessing/` only when it reproduces tracked source inputs.
- Do not add compatibility aliases for old variable names, paths, or schemas. Prefer explicit errors that name the file, field, expected schema, and observed value.
- Keep paper methodology notebooks under `paper_data/notebooks`; do not add new root-level notebooks.

## Data And Git Hygiene

- Do not commit raw weather, HDF5, parquet, zip, release, report, validation-output, cache, or notebook-output artifacts.
- Use `configs/local.yaml` or environment variables for secrets; never commit API keys.
- Run `python scripts/audit_repo_hygiene.py` before committing.
- Run focused tests for the subsystem you touched, then the full test suite when cleanup or shared contracts change.
