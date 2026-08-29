# GitHub Notebook Companion

This directory is the editable notebook companion for the wxdata paper. GitHub
contains the 17 curated notebooks, documentation, code, selected analysis
metadata, and about 66 MB of small supporting inputs. The large curated hourly
datasets are versioned separately at Zenodo DOI
[10.5281/zenodo.21844870](https://doi.org/10.5281/zenodo.21844870).

Begin with [`documentation/START_HERE.md`](documentation/START_HERE.md) and the
per-notebook input map in
[`documentation/NOTEBOOK_INPUTS.md`](documentation/NOTEBOOK_INPUTS.md). The
older notebooks under `notebooks/` remain development sources; the categorized
notebooks below are the canonical public route.

## GitHub layout

```text
paper_data/
  data_flow/       # eight ordered construction and stress-catalog notebooks
  validation/      # four BA, MISO, renewable-loss, and Iowa validation notebooks
  analysis/        # five load-duration, paper-figure, weather-context, and seasonal notebooks
  documentation/   # setup, input map, source map, and process-flow diagrams
  data/
    source_inputs/                              # selected GitHub inputs
    wtk_bchrrr_nsrdb_2007_2023/                # extract from Zenodo; ignored
    taiesm1_historical_ssp245_v022_2000_2099/   # extract from Zenodo; ignored
  manifests/                                    # three selected GitHub metadata CSVs
  DATA_DICTIONARY.md
  SCENARIO_DICTIONARY.md
  SOURCES.md
  paper_crosswalk.csv
```

The notebooks retain compact embedded outputs so GitHub can render representative
figures, tables, and checks. Generated files under `data_flow/outputs/`,
`validation/outputs/`, `analysis/outputs/`, and `notebook_outputs/` are local
run products and are ignored. Notebook outputs are not included in Zenodo.

## Data boundary

The historical archive contains all packaged BA and state products for
2007–2023. The future archive contains complete 2000–2099 TAIESM BA products for
AECI, SWPP, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, and
MISO_8910; pooled scenario metrics for `MISO_SUBREGION_SUM`; and Iowa state
weather, load, wind CF, solar CF, scenario metrics, and stress-event catalogs.
Future metadata files ending in `_release.csv` are filtered to this same scope.

Other TAIESM regions, redundant `installed_2024_scaled` products, raw county
HSDS downloads, Sup3rCC scratch H5 files, notebook scratch outputs, checkpoints,
and caches are outside the curated Zenodo deposit. Large acquisition HDF5 files
also remain outside GitHub; the notebooks document how to recreate them.

## Running notebooks

Open a notebook with its working directory set to its containing category
folder. It reads data directly from `../data` and manifests from
`../manifests`; no package-root discovery cell is required. To reproduce saved
outputs, use **Restart Kernel and Run All**.

The HSDS, NASA/NOAA weather-context, and reV/PySAM acquisition cells
require network access, credentials, or specialist dependencies. GitHub support
inputs, Zenodo data, and compact embedded outputs make those online steps
optional for review. The
offline notebooks require the project environment plus Jupyter, pandas, NumPy,
Matplotlib, SciPy, and Parquet
support. The state-load example additionally uses TELL.

Portfolio percentages are shares of combined wind-plus-solar nameplate
capacity. Hourly energy for total capacity `C_total` is

```text
C_total * (wind_share * wind_CF + solar_share * solar_CF) * 1 hour
```

## Build the Zenodo files

The Zenodo deposit is data-only. Notebooks and their outputs stay in GitHub.
Generate the three small files for review without building the large archives:

```powershell
python scripts/build_paper_release_archives.py --metadata-only
```

After approving `README_DATASET.md`, `LICENSE_DATA.txt`, and
`RELEASE_MANIFEST.csv`, build the final upload set:

```powershell
python scripts/build_paper_release_archives.py --output-dir ../wxdata_zenodo_release --overwrite
```

The final Zenodo upload contains exactly five files:

1. `wxdata_historical_2007_2023.zip`
2. `wxdata_taiesm_curated_2000_2099.zip`
3. `README_DATASET.md`
4. `LICENSE_DATA.txt`
5. `RELEASE_MANIFEST.csv`

The builder fails if the exact 671-file historical and 56-file curated TaiESM
allowlists differ. ZIP members begin with their dataset identifier; repository
paths such as `paper_data/` and `data/` are not stored in the archives.

## Release checklist

- Review all three loose files after the metadata-only build.
- Confirm the manifest has 727 `data_file`, two `loose_file`, and two pending
  `archive` rows, with no repository or personal path prefixes.
- Build and smoke-test the two ZIPs only after documentation approval.
- Confirm the final archive rows have SHA-256 values and `validation_status=pass`.
- Upload the two ZIPs and three loose files to the single Zenodo Dataset record.
- Keep notebooks, notebook outputs, figures, and evolving analysis code in GitHub.

## Provenance

The consolidated Zenodo-facing provenance, schemas, model descriptions, BA and
state coverage, scenario definitions, and limitations are generated in
`README_DATASET.md`. More detailed development documentation remains in this
GitHub repository and is not included in the data deposit.
