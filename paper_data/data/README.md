# Notebook data directory

This directory deliberately combines two distribution channels:

- `source_inputs/` contains the small, redistributable inputs committed with the
  GitHub notebook companion.
- `wtk_bchrrr_nsrdb_2007_2023/` and
  `taiesm1_historical_ssp245_v022_2000_2099/` are the large curated datasets
  distributed through Zenodo DOI
  [10.5281/zenodo.21844870](https://doi.org/10.5281/zenodo.21844870).

The two large dataset directories are ignored by Git. After downloading the
Zenodo files, extract both archives into this directory:

```powershell
Expand-Archive C:\path\to\wxdata_historical_2007_2023.zip -DestinationPath paper_data\data
Expand-Archive C:\path\to\wxdata_taiesm_curated_2000_2099.zip -DestinationPath paper_data\data
```

The resulting layout should be:

```text
paper_data/data/
├── source_inputs/                                  # GitHub
├── wtk_bchrrr_nsrdb_2007_2023/                    # Zenodo
└── taiesm1_historical_ssp245_v022_2000_2099/       # Zenodo
```

Then validate the notebook package:

```powershell
python scripts/check_github_notebooks.py --require-data
```

Do not force-add the extracted Zenodo data, HDF5 acquisition caches, or notebook
output directories to Git.
