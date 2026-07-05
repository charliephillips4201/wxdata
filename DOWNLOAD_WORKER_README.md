# wxdata HSDS Download Worker

Use this repository copy on another Windows computer to download county-weather
and renewable site-weather H5 files from HSDS. Do not copy API keys into the
repo; set them in the shell.

## Setup

```powershell
cd C:\Users\charl\OneDrive\Github\wxdata

$env:HSDS_API_KEY = "your-hsds-key"
$PY = "C:\Users\charl\miniconda3\envs\wxdata\python.exe"

& $PY -m pip install -e .
```

If the Python path is different on the worker computer, update `$PY`.

## County Weather

The default county config is set for TAIESM1 historical and SSP245. Split the
years across workers so two computers do not write the same file.

```powershell
& $PY -m wxdata.cli county-weather download --config configs\national\county_weather.yaml --years 2015-2039 --hsds-profile public --execute
& $PY -m wxdata.cli county-weather download --config configs\national\county_weather.yaml --years 2040-2069 --hsds-profile public --execute
& $PY -m wxdata.cli county-weather download --config configs\national\county_weather.yaml --years 2070-2099 --hsds-profile public --execute
```

Outputs to copy back:

```text
C:\wxdata_local\wxdata\county_weather\sup3rcc\conus_taiesm1_historical_r1i1p1f1\v0.2.2
C:\wxdata_local\wxdata\county_weather\sup3rcc\conus_taiesm1_ssp245_r1i1p1f1\v0.2.2
```

## Site Weather

Run wind and solar separately. Split years across workers as needed.

```powershell
& $PY -m wxdata.cli site-weather download --config configs\ba\all_bas_2000_2099_taiesm1_wind.yaml --years 2015-2039 --kind wind --hsds-profile public --execute
& $PY -m wxdata.cli site-weather download --config configs\ba\all_bas_2000_2099_taiesm1_solar.yaml --years 2015-2039 --kind solar --hsds-profile public --execute
```

Outputs to copy back:

```text
C:\wxdata_local\wxdata\site_weather\sup3rcc\conus_taiesm1_historical_r1i1p1f1\v0.2.2\eia860_2024_operable
C:\wxdata_local\wxdata\site_weather\sup3rcc\conus_taiesm1_ssp245_r1i1p1f1\v0.2.2\eia860_2024_operable
```

After all site-weather files are merged on the main computer, recompute site CF
there.
