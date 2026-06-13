# Net-Load Scenario Dictionary

Net-load scenario files contain one or more `scenario` values per BA and hour.
All scenarios share the same hourly `load_mw`; wind and solar output are derived
from packaged capacity-factor series and the scenario capacity assumptions.
The packaged BA wind/solar CF CSVs are reference resource-availability profiles;
configured loss assumptions are applied during scenario building before CF is
converted to `wind_mw` and `solar_mw`.

| Scenario | Meaning |
| --- | --- |
| `eia_860_2024_{BA_CODE}_operable` | Uses EIA-860 2024 operable wind and solar nameplate capacity assigned to that BA. Example: `eia_860_2024_MISO_operable`. |
| `split_w00_s100` | Synthetic renewable fleet with 0% wind and 100% solar capacity share. |
| `split_w25_s75` | Synthetic renewable fleet with 25% wind and 75% solar capacity share. |
| `split_w50_s50` | Synthetic renewable fleet with 50% wind and 50% solar capacity share. |
| `split_w75_s25` | Synthetic renewable fleet with 75% wind and 25% solar capacity share. |
| `split_w100_s00` | Synthetic renewable fleet with 100% wind and 0% solar capacity share. |

Synthetic split scenarios are written only where both wind and solar resource
series exist and the BA has a renewable capacity basis for scenario construction.
Zero-renewable BAs may contain only their `eia_860_2024_{BA_CODE}_operable`
scenario.

`net_load_mw` is:

```text
load_mw - wind_mw - solar_mw
```

`renew_cf_equiv` is the scenario renewable-output equivalent capacity factor
used by paper analyses that compare renewable mix assumptions.
