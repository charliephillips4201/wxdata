# Getting Started with wxdata

This repo is being rebuilt so you can run one command instead of editing many
hard-coded Python files.

## 1. Create the Python environment

Use the checked-in environment file:

```powershell
conda env create -f environment.yml
conda activate wxdata
pip install -e .[dev]
```

The environment is pinned to Python 3.10. `setuptools<81` is intentional because
the installed `tell`/`reV` versions still import `pkg_resources`.

## 2. Add local API keys

For day-to-day use, keep API keys in an ignored local file:

```powershell
Copy-Item configs\local.example.yaml configs\local.yaml
notepad configs\local.yaml
```

Fill in:

```yaml
api_keys:
  eia: "your-eia-key"
  hsds: "your-hsds-key"
hsds:
  profile: public
  public:
    endpoint: "https://developer.nlr.gov/api/hsds"
  private:
    endpoint: "http://localhost:5101"
    username: ""
    password: ""
    bucket: ""
```

`configs/local.yaml` is ignored by Git, so it gives you local convenience
without publishing secrets. Environment variables still work too if you need
them:

```powershell
$env:EIA_API_KEY = "your-eia-key"
$env:HSDS_API_KEY = "your-hsds-key"
```

Switch `hsds.profile` to `private` when you want the local/private HSDS server.
Switch it back to `public` for the NLR developer API endpoint.

The old literal keys were removed from tracked Python and Markdown files. If a
key was ever committed to GitHub, rotate it.

## 3. Run the tests

This does not need the full data stack:

```powershell
python -m pytest tests/test_wxdata_core.py -q
```

Then check dependencies:

```powershell
wxdata deps
```

## 4. Preview the pilot real-data runs

The MISO and SWPP configs are dry-run by default so you can see the exact
BA-specific files before any large download starts:

```powershell
wxdata county-weather download --config configs/national/county_weather.yaml
wxdata forecast run --config configs/ba/miso_pilot.yaml
wxdata forecast run --config configs/ba/swpp_pilot.yaml
```

The planned files live under:

```text
C:\wxdata_local\wxdata
```

The pilot input CSVs needed by the weather, renewable, and TELL stages live
inside this repo under:

```text
inputs/
```

Forecast target years live in each BA YAML file. The shared county-weather
config is a national source menu: uncomment only the source/year entries you
want to download. SWPP runs as a normal standalone BA. MISO uses the MISO-only
`load.miso_subregions: true` and `renewables.miso_subregions: true` helpers to
produce direct total MISO CSV outputs plus the six subregion CSV outputs.

## 5. Run stages when inputs are ready

County weather is national, not BA-specific. Download it once for the needed
source/year combinations:

```powershell
wxdata county-weather download --config configs/national/county_weather.yaml --execute
```

Then use `--execute` one BA stage at a time:

```powershell
wxdata data download-actuals --config configs/ba/miso_pilot.yaml --execute
wxdata data clean-actuals --config configs/ba/miso_pilot.yaml --kind load --execute
wxdata county-weather aggregate --config configs/ba/miso_pilot.yaml --execute
wxdata site-weather download --config configs/ba/miso_pilot.yaml --execute
wxdata rev-cf compute --config configs/ba/miso_pilot.yaml --execute
wxdata weighted-cf compute --config configs/ba/miso_pilot.yaml --execute
wxdata load forecast --config configs/ba/miso_pilot.yaml --execute
```

Use `configs/ba/swpp_pilot.yaml` for the same stage sequence when testing
SWPP as a standalone BA.

For example:

```powershell
wxdata data download-actuals --config configs/ba/swpp_pilot.yaml --execute
wxdata data clean-actuals --config configs/ba/swpp_pilot.yaml --kind load --execute
wxdata county-weather aggregate --config configs/ba/swpp_pilot.yaml --execute
wxdata site-weather download --config configs/ba/swpp_pilot.yaml --execute
wxdata rev-cf compute --config configs/ba/swpp_pilot.yaml --execute
wxdata weighted-cf compute --config configs/ba/swpp_pilot.yaml --execute
wxdata load forecast --config configs/ba/swpp_pilot.yaml --execute
```

For renewables, the default SAM configs live under `configs/sam/`; wind defaults
to `configs/sam/wind_gen_standard_no_losses_2.json`, and solar defaults to
`configs/sam/i_pvwattsv8_single_axis_backtracking_no_losses.json`. Override them
in YAML with `renewables.wind_sam_file` / `renewables.solar_sam_file`, or for a
single run with `--wind-sam-file` / `--solar-sam-file`. For load, keep
`load.mode: tell` for the real run; `actual_passthrough` is only for tiny smoke
tests.

## 6. Use configs for source timing

`configs/national/county_weather.yaml` lists national county-weather source/year
downloads. Files under `configs/ba/` list BA-specific source choices and
final target years. For example, Sup3rCC can overlap with BCHRRR/NSRDB without
overwriting outputs because confirmed Sup3rCC model paths get compact registry
labels automatically. `source_label` is only an override for custom labels.
Sup3rCC year coverage varies by model/version, so put the actual `years` or
`year_range` in the relevant config instead of relying on a Python constant.
County-weather entries can set `hsds_profile` individually when you want one
source or year span to use public HSDS and another to use private HSDS.

## 7. Make verification plots against copied publication outputs

After wxdata products exist, generate candidate plots from wxdata outputs and
compare them to the copied publication verification folder under `inputs/` with
`--compare-dir`. The command does not silently fall back to reference data in
wxdata mode.

```powershell
wxdata plots publication-verification --config configs/ba/miso_pilot.yaml --input-source wxdata --output-dir C:\wxdata_local\wxdata\plots\publication_verification\miso --compare-dir inputs\verification\publication\miso
```

## 8. Maintainer Docs

After the first dry run, use these docs to understand what each stage is doing:

- `docs/MAINTAINER_GUIDE.md`
- `docs/TROUBLESHOOTING.md`
- `docs/DATA_CONTRACTS.md`
