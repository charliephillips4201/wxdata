# MISO Renewable GID Map

`miso_renewable_gid_map.csv` is the editable mapping from each MISO renewable
resource grid point to the MISO renewable subregion used for validation and
post-processing.

Columns:

- `generator_set`: generator input folder, such as `eia860_2024_operable`
- `source_key`: regridded resource key, such as `bchrrr`, `nsrdb`, or
  `sup3rcc_wind_mriesm20_ssp585`
- `gid`: HSDS/reV resource gid in that source grid
- `miso_lrz`: MISO LRZ label
- `ba_code`: wxdata MISO subregion code, such as `MISO_0001`
- `ba_number`: numeric suffix used by TELL/MISO conventions
- `assignment_source`: where the assignment came from
- `notes`: free-form manual notes

The shapefile-derived LRZ assignment is only a starting point. Manual edits in
this CSV are intentionally allowed so wind and solar sites can be corrected
without redownloading total MISO H5 files.
