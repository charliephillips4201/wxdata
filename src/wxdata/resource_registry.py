"""Canonical HSDS source registry for the wxdata pipeline."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
import re


DEFAULT_SUP3RCC_MODEL = "conus_mriesm20_ssp585_r1i1p1f1"
RESOURCE_ALIASES = {
    "sup3rcc_wind": "sup3rcc",
    "sup3rcc_solar": "sup3rcc",
}


@dataclass(frozen=True)
class ResourceSpec:
    """One HSDS resource family used by load or renewable workflows."""

    key: str
    label: str
    path_template: str
    first_year: int | None
    last_year: int | None
    roles: tuple[str, ...]
    variables: tuple[str, ...]
    notes: str = ""
    climate_model: str = ""

    def path_for_year(self, year: int) -> str:
        return self.path_template.format(year=year, model=self.climate_model or DEFAULT_SUP3RCC_MODEL)


@dataclass(frozen=True)
class Sup3rccModelSpec:
    """One concrete Sup3rCC model/version found in the HSDS tree."""

    path: str
    shortname: str
    first_year: int
    last_year: int

    @property
    def full_name(self) -> str:
        """Return the base HSDS model folder name without version subfolders."""

        return self.path.split("/", 1)[0]

    @property
    def version(self) -> str:
        """Return the HSDS version subfolder, if this model is versioned."""

        parts = self.path.split("/", 1)
        return parts[1] if len(parts) == 2 else ""

    @property
    def path_template(self) -> str:
        """Return the exact HSDS file-template for this model/version."""

        return sup3rcc_path_template(self.path)


SUP3RCC_MODEL_SPECS = (
    # These were parsed from the HSDS Sup3rCC tree. Add new model/version folders here.
    Sup3rccModelSpec(
        path="conus_ecearth3_ssp585_r1i1p1f1",
        shortname="ecearth3_ssp585",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_ecearth3cc_historical_r1i1p1f1/v0.2.2",
        shortname="ecearth3cc_historical_v022",
        first_year=2000,
        last_year=2014,
    ),
    Sup3rccModelSpec(
        path="conus_ecearth3cc_ssp245_r1i1p1f1/v0.2.2",
        shortname="ecearth3cc_ssp245_v022",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_ecearth3veg_historical_r1i1p1f1/v0.2.2",
        shortname="ecearth3veg_historical_v022",
        first_year=2000,
        last_year=2014,
    ),
    Sup3rccModelSpec(
        path="conus_ecearth3veg_ssp245_r1i1p1f1/v0.2.2",
        shortname="ecearth3veg_ssp245_v022",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_gfdlcm4_historical_r1i1p1f1/v0.2.2",
        shortname="gfdlcm4_historical_v022",
        first_year=2000,
        last_year=2014,
    ),
    Sup3rccModelSpec(
        path="conus_gfdlcm4_ssp245_r1i1p1f1/v0.2.2",
        shortname="gfdlcm4_ssp245_v022",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_mpiesm12hr_historical_r1i1p1f1/v0.2.2",
        shortname="mpiesm12hr_historical_v022",
        first_year=2000,
        last_year=2014,
    ),
    Sup3rccModelSpec(
        path="conus_mpiesm12hr_ssp245_r1i1p1f1/v0.2.2",
        shortname="mpiesm12hr_ssp245_v022",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_mriesm20_historical_r1i1p1f1/v0.2.2",
        shortname="mriesm20_historical_v022",
        first_year=2000,
        last_year=2014,
    ),
    Sup3rccModelSpec(
        path="conus_mriesm20_ssp585_r1i1p1f1",
        shortname="mriesm20_ssp585",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_mriesm20_ssp585_r1i1p1f1/v0.2.2",
        shortname="mriesm20_ssp585_v022",
        first_year=2015,
        last_year=2059,
    ),
    Sup3rccModelSpec(
        path="conus_taiesm1_historical_r1i1p1f1/v0.2.2",
        shortname="taiesm1_historical_v022",
        first_year=2000,
        last_year=2014,
    ),
    Sup3rccModelSpec(
        path="conus_taiesm1_ssp245_r1i1p1f1/v0.2.2",
        shortname="taiesm1_ssp245_v022",
        first_year=2015,
        last_year=2099,
    ),
)
SUP3RCC_MODELS = tuple(spec.path for spec in SUP3RCC_MODEL_SPECS)
SUP3RCC_MODEL_BY_PATH = {spec.path: spec for spec in SUP3RCC_MODEL_SPECS}


RESOURCE_SPECS: dict[str, ResourceSpec] = {
    "wtk": ResourceSpec(
        key="wtk",
        label="Wind Toolkit",
        path_template="/nrel/wtk/conus/wtk_conus_{year}.h5",
        first_year=2007,
        last_year=2014,
        roles=("load_weather", "wind_weather"),
        variables=(
            "temperature_2m",
            "windspeed_10m",
            "relativehumidity_2m",
            "pressure_0m",
            "windspeed_100m",
            "winddirection_100m",
        ),
        notes="Used for historical wind and load-weather years before BCHRRR.",
    ),
    "bchrrr": ResourceSpec(
        key="bchrrr",
        label="BC-HRRR",
        path_template="/nrel/wtk/bchrrr/v1.0.0/bchrrr_conus_{year}.h5",
        first_year=2015,
        last_year=2023,
        roles=("load_weather", "wind_weather"),
        variables=(
            "temperature_2m",
            "windspeed_10m",
            "specifichumidity_2m",
            "relativehumidity_2m",
            "pressure_0m",
            "windspeed_100m",
            "winddirection_100m",
        ),
        notes="Preferred historical load/wind resource for 2015-2023.",
    ),
    "nsrdb": ResourceSpec(
        key="nsrdb",
        label="NSRDB GOES aggregate",
        path_template="/nrel/nsrdb/GOES/aggregated/v4.0.0/nsrdb_{year}.h5",
        first_year=2007,
        last_year=2023,
        roles=("load_weather", "solar_weather"),
        variables=("dni", "dhi", "ghi", "air_temperature", "wind_speed"),
        notes="Supplies GHI for load weather and solar variables for reV.",
    ),
    "sup3rcc": ResourceSpec(
        key="sup3rcc",
        label="Sup3rCC",
        path_template="/nrel/sup3rcc/{model}/sup3rcc_{model}_{year}.h5",
        first_year=None,
        last_year=None,
        roles=("load_weather", "wind_weather", "solar_weather"),
        variables=(
            "temperature_2m",
            "windspeed_10m",
            "relativehumidity_2m",
            "pressure_0m",
            "ghi",
            "dni",
            "dhi",
            "windspeed_100m",
            "winddirection_100m",
        ),
        notes="Year coverage varies by Sup3rCC model/version; set years in the run config.",
        climate_model=DEFAULT_SUP3RCC_MODEL,
    ),
}


def sup3rcc_path_template(model: str, year_token: str = "{year}") -> str:
    """Return a Sup3rCC path template, handling versioned model subfolders."""

    model_path = str(model).strip("/")
    file_stem = model_path.split("/", 1)[0]
    return f"/nrel/sup3rcc/{model_path}/sup3rcc_{file_stem}_{year_token}.h5"


def _fallback_sup3rcc_shortname(model: str) -> str:
    parts = [part for part in str(model).strip("/").split("/") if part]
    base = parts[0] if parts else str(model)
    base = base.removeprefix("conus_")
    base = re.sub(r"_r\d+i\d+p\d+f\d+$", "", base)
    label = re.sub(r"[^A-Za-z0-9_.-]+", "_", base).strip("_").lower() or "unknown"
    version = next((part for part in parts[1:] if re.match(r"^v?\d+(\.\d+)+$", part.lower())), "")
    if version:
        digits = "".join(part for part in version.lower().lstrip("v") if part.isdigit())
        version_label = f"v{digits}" if digits else version.lower()
        return f"{label}_{version_label}"
    return label


def sup3rcc_model_spec(model: str) -> Sup3rccModelSpec | None:
    """Return registry metadata for a Sup3rCC model path, if known."""

    return SUP3RCC_MODEL_BY_PATH.get(str(model).strip("/"))


def sup3rcc_model_shortname(model: str) -> str:
    """Return the confirmed compact label for a Sup3rCC model path."""

    spec = sup3rcc_model_spec(model)
    return spec.shortname if spec else _fallback_sup3rcc_shortname(model)


def normalize_resource_source(source: str) -> str:
    """Return the HSDS resource key for a pipeline source label."""

    key = source.strip().lower()
    return RESOURCE_ALIASES.get(key, key)


def resource_path(source: str, year: int, *, climate_model: str | None = None) -> str:
    """Return the HSDS path for a configured source/year."""

    key = normalize_resource_source(source)
    if key not in RESOURCE_SPECS:
        raise ValueError(f"Unsupported weather source: {source}")
    spec = RESOURCE_SPECS[key]
    if key == "sup3rcc":
        model = climate_model or spec.climate_model or DEFAULT_SUP3RCC_MODEL
        return sup3rcc_path_template(model, str(year))
    return spec.path_for_year(year)


def resource_relative_path(source: str, year: int, *, climate_model: str | None = None) -> Path:
    """Return the local path fragment that mirrors the HSDS path below /nrel."""

    rel = resource_path(source, year, climate_model=climate_model).lstrip("/")
    if rel.startswith("nrel/"):
        rel = rel[len("nrel/") :]
    return Path(rel)


def source_reference_rows() -> list[dict[str, object]]:
    """Return a tabular source reference suitable for CSV/Markdown output."""

    rows: list[dict[str, object]] = []
    for spec in RESOURCE_SPECS.values():
        model_specs: tuple[Sup3rccModelSpec | None, ...] = (
            SUP3RCC_MODEL_SPECS if spec.key == "sup3rcc" else (None,)
        )
        for model_spec in model_specs:
            path_template = spec.path_template
            first_year = spec.first_year or ""
            last_year = spec.last_year or ""
            model = ""
            full_name = ""
            version = ""
            shortname = ""
            if spec.key == "sup3rcc" and model_spec:
                model = model_spec.path
                full_name = model_spec.full_name
                version = model_spec.version
                shortname = model_spec.shortname
                first_year = model_spec.first_year
                last_year = model_spec.last_year
                path_template = model_spec.path_template
            rows.append(
                {
                    "source": spec.key,
                    "label": spec.label,
                    "model": model,
                    "full_name": full_name,
                    "version": version,
                    "shortname": shortname,
                    "first_year": first_year,
                    "last_year": last_year,
                    "roles": ",".join(spec.roles),
                    "variables": ",".join(spec.variables),
                    "path_template": path_template,
                    "notes": (
                        "Year coverage varies by Sup3rCC model/version; set years in the run config."
                        if spec.key == "sup3rcc"
                        else spec.notes
                    ),
                }
            )
    return rows


def write_source_reference_csv(path: str | Path) -> Path:
    """Write the canonical source/model reference CSV."""

    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = source_reference_rows()
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return output
