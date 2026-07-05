# MISO Subregion Spreadsheet

`eia860_2024_operable_miso_subregions.xlsx` is the runtime source for MISO
renewable BA-code assignments.

`preprocessing/build_miso_subregion_mapping.py` creates the first version by
overlaying total MISO regridded points on the MISO Market shapefile. If the
overlay misses a point, leave the row in the spreadsheet and manually fill
`miso_lrz`, `ba_code`, and `ba_number`. Normal wxdata commands read the edited
spreadsheet automatically; no extra CLI argument is needed.
