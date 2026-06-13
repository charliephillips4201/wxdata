# BA Coverage

This document records BA coverage for the current all-BA configs.

## Sources

- BA universe: unique `BA_Code` values in `inputs/county_mapping/ba_service_territory_2019.csv`, plus the total `MISO` BA.
- Renewable farm coverage: `inputs/eia860/filtered/eia_860_2024_*_operable.csv`, using `Technology == Onshore Wind Turbine` for wind and `Technology == Solar Photovoltaic` for solar.
- MISO renewable subregions: derived from the total MISO renewable mappings in `inputs/regridded_points/eia860_2024_operable/MISO_wtk.csv` and `inputs/regridded_points/eia860_2024_operable/MISO_nsrdb.csv`, using the LRZ-to-BA mapping in `src/wxdata/miso.py`.
- Load forecast coverage: `configs/ba/all_bas_2007_2059_load.yaml` targets the full BA universe. The "with load forecasts" and "without load forecasts" lists below reflect generated 2007-2059 BA load CSVs present under `C:/wxdata_local/wxdata/ba_load` for the current all-BA run.

## Summary

### Single Coverage Sets

| Coverage set | Count | Notes |
| --- | ---: | --- |
| All BAs used in the repo | 66 | County-mapping BA universe plus total `MISO`. |
| BAs with generated load forecasts | 60 | Generated 2007-2059 load CSVs are present under `C:/wxdata_local/wxdata/ba_load`. |
| BAs without generated load forecasts | 6 | Targeted by the all-BA load config, but no generated 2007-2059 load CSVs are currently present. |
| BAs with wind farms | 36 | EIA-860 2024 operable onshore wind, plus MISO renewable subregions derived from LRZ assignments. |
| BAs without wind farms | 30 | No EIA-860 2024 operable onshore wind assignment in the current repo inputs. |
| BAs with solar farms | 54 | EIA-860 2024 operable solar PV, plus MISO renewable subregions derived from LRZ assignments. |
| BAs without solar farms | 12 | No EIA-860 2024 operable solar PV assignment in the current repo inputs. |
| BAs with both wind and solar farms | 36 | Same as the wind-farm set because every wind BA also has solar in current inputs. |
| BAs with wind farms but no solar farms | 0 | None in current inputs. |
| BAs with solar farms but no wind farms | 18 | Solar-only renewable BAs. |
| BAs with neither wind nor solar farms | 12 | Zero-renewable BAs in current EIA-860 2024 operable inputs. |

### Load Intersections

| Coverage set | Count | Missing from the broader renewable set |
| --- | ---: | --- |
| BAs with wind farms, solar farms, and generated load forecasts | 35 | `NBSO` has wind and solar but no generated load forecast. |
| BAs with wind farms and generated load forecasts | 35 | `NBSO` has wind but no generated load forecast. |
| BAs with solar farms and generated load forecasts | 51 | `HECO`, `NBSO`, and `SEPA` have solar but no generated load forecast. |

### Mutually Exclusive Wind/Solar/Load Buckets

| Wind farms | Solar farms | Generated load forecasts | Count | BAs |
| --- | --- | --- | ---: | --- |
| Yes | Yes | Yes | 35 | AECI, AVA, AZPS, BPAT, CISO, EPE, ERCO, IPCO, ISNE, LDWP, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NEVP, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SPA, SRP, SWPP, TEPC, TVA, WACM, WALC, WAUW |
| Yes | Yes | No | 1 | NBSO |
| Yes | No | Yes | 0 | None |
| Yes | No | No | 0 | None |
| No | Yes | Yes | 16 | BANC, CPLE, DUK, FMPP, FPC, FPL, GVL, IID, JEA, LGEE, SC, SCEG, SEC, SOCO, TAL, TEC |
| No | Yes | No | 2 | HECO, SEPA |
| No | No | Yes | 9 | AEC, CHPD, DOPD, GCPD, HST, NSB, SCL, TIDC, TPWR |
| No | No | No | 3 | AMPL, CEA, OVEC |

## All BAs Used In The Repo

AEC, AECI, AMPL, AVA, AZPS, BANC, BPAT, CEA, CHPD, CISO, CPLE, DOPD, DUK, EPE, ERCO, FMPP, FPC, FPL, GCPD, GVL, HECO, HST, IID, IPCO, ISNE, JEA, LDWP, LGEE, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NBSO, NEVP, NSB, NWMT, NYIS, OVEC, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SC, SCEG, SCL, SEC, SEPA, SOCO, SPA, SRP, SWPP, TAL, TEC, TEPC, TIDC, TPWR, TVA, WACM, WALC, WAUW

## BAs Used For Load Forecasting

The all-BA load config targets all BAs listed above. Generated 2007-2059 load forecast outputs are currently present for:

AEC, AECI, AVA, AZPS, BANC, BPAT, CHPD, CISO, CPLE, DOPD, DUK, EPE, ERCO, FMPP, FPC, FPL, GCPD, GVL, HST, IID, IPCO, ISNE, JEA, LDWP, LGEE, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NEVP, NSB, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SC, SCEG, SCL, SEC, SOCO, SPA, SRP, SWPP, TAL, TEC, TEPC, TIDC, TPWR, TVA, WACM, WALC, WAUW

`NSB` is included in the internal all-BA load forecast outputs above and in the 2007-2023 net-load and paper-data package configs.

## BAs With Wind Farms

AECI, AVA, AZPS, BPAT, CISO, EPE, ERCO, IPCO, ISNE, LDWP, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NBSO, NEVP, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SPA, SRP, SWPP, TEPC, TVA, WACM, WALC, WAUW

## BAs With Solar Farms

AECI, AVA, AZPS, BANC, BPAT, CISO, CPLE, DUK, EPE, ERCO, FMPP, FPC, FPL, GVL, HECO, IID, IPCO, ISNE, JEA, LDWP, LGEE, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NBSO, NEVP, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SC, SCEG, SEC, SEPA, SOCO, SPA, SRP, SWPP, TAL, TEC, TEPC, TVA, WACM, WALC, WAUW

## BAs With Wind Farms, Solar Farms, And Generated Load Forecasts

AECI, AVA, AZPS, BPAT, CISO, EPE, ERCO, IPCO, ISNE, LDWP, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NEVP, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SPA, SRP, SWPP, TEPC, TVA, WACM, WALC, WAUW

## BAs With Wind Farms And Generated Load Forecasts

AECI, AVA, AZPS, BPAT, CISO, EPE, ERCO, IPCO, ISNE, LDWP, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NEVP, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SPA, SRP, SWPP, TEPC, TVA, WACM, WALC, WAUW

## BAs With Solar Farms And Generated Load Forecasts

AECI, AVA, AZPS, BANC, BPAT, CISO, CPLE, DUK, EPE, ERCO, FMPP, FPC, FPL, GVL, IID, IPCO, ISNE, JEA, LDWP, LGEE, MISO, MISO_0001, MISO_0004, MISO_0006, MISO_0027, MISO_0035, MISO_8910, NEVP, NWMT, NYIS, PACE, PACW, PGE, PJM, PNM, PSCO, PSEI, SC, SCEG, SEC, SOCO, SPA, SRP, SWPP, TAL, TEC, TEPC, TVA, WACM, WALC, WAUW

## BAs With Wind Farms But No Solar Farms

None.

## BAs With Solar Farms But No Wind Farms

BANC, CPLE, DUK, FMPP, FPC, FPL, GVL, HECO, IID, JEA, LGEE, SC, SCEG, SEC, SEPA, SOCO, TAL, TEC

These BAs can have header-only wind regridded CSVs. That means the BA was processed for renewable mapping, but EIA-860 2024 operable data did not include onshore wind generators for that BA.

## BAs With Neither Wind Nor Solar Farms

AEC, AMPL, CEA, CHPD, DOPD, GCPD, HST, NSB, OVEC, SCL, TIDC, TPWR

These BAs do not currently have `eia_860_2024_${BA}_operable.csv` files under `inputs/eia860/filtered`, and they do not currently have wind or solar regridded CSVs under `inputs/regridded_points/eia860_2024_operable`. They should be treated as zero-renewable BAs rather than missing renewable weather inputs.

## BAs That Do Not Have Generated Load Forecasts

AMPL, CEA, HECO, NBSO, OVEC, SEPA

The all-BA load config still targets these BAs. They are listed here because no generated 2007-2059 BA load forecast CSVs are currently present for them under `C:/wxdata_local/wxdata/ba_load`.
