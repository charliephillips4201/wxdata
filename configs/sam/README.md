# SAM Configs

These reV/PySAM JSON files are used by the pilot renewables stages.

- `wind_gen_standard_no_losses_2.json` is the production default wind
  configuration.
- `wind_gen_custom_losses_v1.json`, `wind_gen_custom_losses_v2.json`, and
  `wind_gen_custom_losses_v3.json` are retained only for sensitivity checks.
- `i_pvwattsv8_single_axis_backtracking_no_losses.json` is the production
  default solar single-axis tracking configuration with backtracking and the
  PVWatts aggregate scalar `losses` set to zero.
- `i_pvwattsv8_single_axis_backtracking.json` keeps the same solar tracking
  configuration with the PVWatts default aggregate scalar loss value.

They are tracked so the pilot configs can run without depending on another
local checkout path.
