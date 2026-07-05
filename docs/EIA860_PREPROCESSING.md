# EIA-860 Preprocessing

These one-time preprocessing scripts create the small renewable point-mapping inputs used directly by
the weather and CF stages. They are intentionally separate so each step is easy
to inspect.

## Scripts

| Script | Function | Main inputs | Main outputs |
| --- | --- | --- | --- |
| `preprocessing/merge_eia860.py` | Merge raw plant lat/lon data onto generator records, filter to wind and solar, and write one CSV per BA. | EIA-860 `2___Plant_Y{year}.xlsx`, EIA-860 `3_1_Generator_Y{year}.xlsx` | `inputs/eia860/filtered/eia_860_{year}_{BA}_{status}.csv` |
| `preprocessing/regrid_eia860.py` | Map each BA's renewable plants to nearest HSDS resource gids. | Filtered EIA CSVs, HSDS resource metadata, `inputs/fips/state_and_county_fips_codes.csv` | Regridded CSVs under the folder passed to `--output-dir` |
| `preprocessing/compare_regridded.py` | Compare regenerated regridded files against a reference folder. | Staged regridded CSVs and reference regridded CSVs | `reports/regridded_compare.csv` |
| `preprocessing/build_miso_subregion_mapping.py` | Overlay total MISO regridded points on the MISO Market shapefile and write the reviewed runtime spreadsheet. | `inputs/regridded_points/eia860_2024_operable/MISO_{source}.csv`, MISO Market shapefile | `inputs/miso_subregions/eia860_2024_operable_miso_subregions.xlsx` and validation reports |
| `preprocessing/run_eia860_preprocess.py` | Convenience wrapper that runs merge, one or many regrid jobs, and compare in order. | Same as above | Staged files under `reports/eia860_regridded_candidate` plus compare report |

When you pass an explicit BA list, `merge_eia860.py` writes one filtered file
for each requested BA even if that BA has no renewable rows. `regrid_eia860.py`
then writes a header-only `{BA}_{source}.csv` whenever the BA has no installed
sites for that source, such as wind-only, solar-only, or no-site cases. Those
empty CSVs are intentional inputs to the main pipeline.

## Paths

Run from the repository root:

```powershell
cd path\to\wxdata
```

Default raw EIA inputs:

```text
inputs\eia860\raw\2022\2___Plant_Y2022.xlsx
inputs\eia860\raw\2022\3_1_Generator_Y2022.xlsx
```

Default wxdata inputs and outputs:

```text
inputs\eia860\filtered
inputs\fips\state_and_county_fips_codes.csv
inputs\shapefiles\miso_lrz\MISO Market.shp
inputs\regridded_points
reports\eia860_regridded_candidate
reports\regridded_compare.csv
```

For example, SWPP 2024 operable BCHRRR points are stored as:

```text
inputs\regridded_points\eia860_2024_operable\SWPP_bchrrr.csv
```

## Staging vs. Authoritative Inputs

The main wxdata download flow reads renewable site mappings from:

```text
inputs\regridded_points
```

The wrapper command writes regenerated files to a staging folder by default:

```text
reports\eia860_regridded_candidate
```

That is intentional. Use the staging folder to sanity-check and compare newly
generated files before making them authoritative. After review, promote the
good files into `inputs\regridded_points`. `site_weather.py` does not read from
`reports\eia860_regridded_candidate`.

## MISO and SWPP 2022 Check

This creates staged files in `reports/` so the checked inputs are not
overwritten during validation.

```powershell
conda run -n wxdata python preprocessing\merge_eia860.py --year 2022 --ba MISO,SWPP
```

SWPP has no subregion logic:

```powershell
conda run -n wxdata python preprocessing\regrid_eia860.py --year 2022 --ba SWPP --source bchrrr,nsrdb --output-dir reports\eia860_regridded_candidate --hsds-profile local
```

MISO writes one total MISO mapping with a starter `miso_lrz` column. The normal
pipeline does not need per-subregion regridded CSV files. Instead, build the
reviewed MISO spreadsheet after the total MISO files are regenerated. The
spreadsheet maps each total-MISO renewable `gid` to `miso_lrz`, `ba_code`, and
`ba_number`.

```powershell
conda run -n wxdata python preprocessing\regrid_eia860.py --year 2022 --ba MISO --source bchrrr,nsrdb --output-dir reports\eia860_regridded_candidate --hsds-profile local
```

For the current 2024 operable runtime spreadsheet:

```powershell
python preprocessing\build_miso_subregion_mapping.py
```

Then compare the regenerated files against the reference inputs:

```powershell
conda run -n wxdata python preprocessing\compare_regridded.py --staging-dir reports\eia860_regridded_candidate --reference-dir inputs\regridded_points
```

## Public HSDS

Use public HSDS by changing the profile and adding an API key:

```powershell
conda run -n wxdata python preprocessing\regrid_eia860.py --year 2022 --ba SWPP --source bchrrr,nsrdb --hsds-profile public --hsds-api-key YOUR_KEY
```

## Sup3rCC

Sup3rCC model years differ by model, so the regrid script lets you choose the
metadata year directly instead of assuming one fixed range:

```powershell
conda run -n wxdata python preprocessing\regrid_eia860.py --year 2024 --ba SWPP --source sup3rcc_wind --climate-model conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2 --source-label ecearth3cc_ssp245_v022 --grid-year 2015 --hsds-profile local
```

Use `sup3rcc_wind` for wind-only mappings and `sup3rcc_solar` for solar-only
mappings when the downstream run keeps wind and solar separate.
Use a compact `--source-label` for Sup3RCC so the filename names the exact grid,
for example:

```text
inputs\regridded_points\eia860_2024_operable\SWPP_sup3rcc_wind_ecearth3cc_ssp245_v022.csv
```

For a full checked staged run, use the wrapper's registry-driven source
expansion. `--all-sources` runs `wtk`, `bchrrr`, `nsrdb`, and
`sup3rcc_wind`/`sup3rcc_solar` for every confirmed Sup3RCC model/version listed
in `docs/weather_source_reference.csv`.

```powershell
conda run -n wxdata python preprocessing\run_eia860_preprocess.py --year 2024 --status Operable --all-sources --staging-dir reports\eia860_regridded_candidate --hsds-profile local --hsds-endpoint http://localhost:5101 --hsds-bucket nrel-pds-hsds
```

Run the same command for `--status Proposed`, and for EIA-860 year `2022`, to
refresh all four staged sets before promoting anything into
`inputs/regridded_points`.
