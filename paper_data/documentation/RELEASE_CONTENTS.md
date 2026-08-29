# GitHub and Zenodo contents

The notebooks and data use separate versioning channels. GitHub is the editable
methodology record; Zenodo is the fixed, citable data release.

## GitHub notebook companion

Commit these materials to GitHub:

- eight notebooks under `paper_data/data_flow/`;
- four notebooks under `paper_data/validation/`;
- five notebooks under `paper_data/analysis/`;
- `paper_data/documentation/`, the process-flow diagrams, and the paper crosswalk;
- the selected small inputs under `paper_data/data/source_inputs/`;
- the three selected analysis metadata CSVs under `paper_data/manifests/`;
- repository code, configurations, tests, `environment.yml`, and `pyproject.toml`.

The notebooks retain compact embedded outputs for GitHub rendering. Do not add
the generated `data_flow/outputs/`, `validation/outputs/`, `analysis/outputs/`,
or `notebook_outputs/` directories.

## Zenodo dataset

Upload exactly these five files to DOI `10.5281/zenodo.21844870`:

1. `wxdata_historical_2007_2023.zip`
2. `wxdata_taiesm_curated_2000_2099.zip`
3. `README_DATASET.md`
4. `LICENSE_DATA.txt`
5. `RELEASE_MANIFEST.csv`

The Zenodo files contain curated data only. They contain no `.ipynb` files,
embedded notebook outputs, notebook-generated figures, source-input caches, or
development HDF5 files.

## Local but not published through Git

The following remain ignored:

- the two extracted Zenodo dataset directories under `paper_data/data/`;
- county/site-weather and site-CF HDF5 acquisition caches;
- Sup3rCC scratch snapshots;
- notebook checkpoints, credentials, caches, and generated output directories.

Run `python scripts/check_github_notebooks.py` before committing the GitHub
companion. After downloading and extracting the Zenodo archives, run the same
command with `--require-data` to verify the complete runnable layout.
