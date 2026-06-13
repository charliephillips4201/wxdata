# MISO Subregion Workbook

`eia860_2024_operable_miso_subregions.xlsx` is the runtime source for MISO
renewable subregion labels.

`preprocessing/build_miso_subregion_mapping.py` creates the first version by
overlaying total MISO regridded points on the MISO Market shapefile. If the
overlay misses a point, leave the row in the workbook and manually fill
`miso_lrz` and `miso_subregion`. Normal wxdata commands read the edited
workbook automatically; no extra CLI argument is needed.
