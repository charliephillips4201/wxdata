"""Shared load/TELL settings helpers."""

from __future__ import annotations

from typing import Any

from wxdata.config import WxDataConfig


BASE_X_VARIABLES = [
    "temperature_2m",
    "specifichumidity_2m",
    "windspeed_10m",
    "ghi",
    "Population",
]
LEGACY_X_VARIABLE_ALIASES = {
    "temp": "temperature_2m",
    "q": "specifichumidity_2m",
    "wind": "windspeed_10m",
    "rh": "relativehumidity_2m",
    "pressure_hpa": "pressure_0m",
}

# Representative local time zones for BA-level load calendar features. Outputs
# and joins stay on UTC; these zones only drive local-hour/day/holiday context.
BA_LOCAL_TIMEZONES = {
    "AEC": "America/Chicago",  # PowerSouth Energy Cooperative
    "AECI": "America/Chicago",  # Associated Electric Cooperative Inc.
    "AMPL": "America/Anchorage",  # Anchorage Municipal Light and Power
    "AVA": "America/Los_Angeles",  # Avista Corporation
    "AZPS": "America/Phoenix",  # Arizona Public Service Company
    "BANC": "America/Los_Angeles",  # Balancing Authority of Northern California
    "BPAT": "America/Los_Angeles",  # Bonneville Power Administration
    "CEA": "America/Anchorage",  # Chugach Electric Association Inc.
    "CHPD": "America/Los_Angeles",  # PUD No. 1 of Chelan County
    "CISO": "America/Los_Angeles",  # California Independent System Operator
    "CPLE": "America/New_York",  # Duke Energy Progress East
    "DOPD": "America/Los_Angeles",  # PUD No. 1 of Douglas County
    "DUK": "America/New_York",  # Duke Energy Carolinas
    "EPE": "America/Denver",  # El Paso Electric Company
    "ERCO": "America/Chicago",  # Electric Reliability Council of Texas Inc.
    "FMPP": "America/New_York",  # Florida Municipal Power Pool
    "FPC": "America/New_York",  # Duke Energy Florida Inc.
    "FPL": "America/New_York",  # Florida Power & Light Company
    "GCPD": "America/Los_Angeles",  # PUD No. 2 of Grant County
    "GVL": "America/New_York",  # Gainesville Regional Utilities
    "HECO": "Pacific/Honolulu",  # Hawaiian Electric Company Inc.
    "HST": "America/New_York",  # City of Homestead
    "IID": "America/Los_Angeles",  # Imperial Irrigation District
    "IPCO": "America/Denver",  # Idaho Power Company
    "ISNE": "America/New_York",  # ISO New England Inc.
    "JEA": "America/New_York",  # JEA
    "LDWP": "America/Los_Angeles",  # Los Angeles Department of Water and Power
    "LGEE": "America/New_York",  # Louisville Gas & Electric Company and Kentucky Utilities
    "MISO": "America/Chicago",  # Midcontinent Independent Transmission System Operator Inc.
    "MISO_0001": "America/Chicago",  # MISO subregion 0001
    "MISO_0004": "America/Chicago",  # MISO subregion 0004
    "MISO_0006": "America/New_York",  # MISO subregion 0006
    "MISO_0027": "America/New_York",  # MISO subregion 0027
    "MISO_0035": "America/Chicago",  # MISO subregion 0035
    "MISO_8910": "America/Chicago",  # MISO subregion 8910
    "NBSO": "America/Moncton",  # New Brunswick System Operator
    "NEVP": "America/Los_Angeles",  # Nevada Power Company
    "NSB": "America/New_York",  # New Smyrna Beach Utilities Commission
    "NWMT": "America/Denver",  # NorthWestern Energy
    "NYIS": "America/New_York",  # New York Independent System Operator
    "OVEC": "America/New_York",  # Ohio Valley Electric Corporation
    "PACE": "America/Denver",  # PacifiCorp - East
    "PACW": "America/Los_Angeles",  # PacifiCorp - West
    "PGE": "America/Los_Angeles",  # Portland General Electric Company
    "PJM": "America/New_York",  # PJM Interconnection LLC
    "PNM": "America/Denver",  # Public Service Company of New Mexico
    "PSCO": "America/Denver",  # Public Service Company of Colorado
    "PSEI": "America/Los_Angeles",  # Puget Sound Energy
    "SC": "America/New_York",  # South Carolina Public Service Authority
    "SCEG": "America/New_York",  # South Carolina Electric & Gas Company
    "SCL": "America/Los_Angeles",  # Seattle City Light
    "SEC": "America/New_York",  # Seminole Electric Cooperative
    "SEPA": "America/New_York",  # Southeastern Power Administration
    "SOCO": "America/New_York",  # Southern Company Services Inc. - Transmission
    "SPA": "America/Chicago",  # Southwestern Power Administration
    "SRP": "America/Phoenix",  # Salt River Project
    "SWPP": "America/Chicago",  # Southwest Power Pool
    "TAL": "America/New_York",  # City of Tallahassee
    "TEC": "America/New_York",  # Tampa Electric Company
    "TEPC": "America/Phoenix",  # Tucson Electric Power Company
    "TIDC": "America/Los_Angeles",  # Turlock Irrigation District
    "TPWR": "America/Los_Angeles",  # City of Tacoma Department of Public Utilities Light Division
    "TVA": "America/Chicago",  # Tennessee Valley Authority
    "WACM": "America/Denver",  # Western Area Power Administration - Rocky Mountain Region
    "WALC": "America/Phoenix",  # Western Area Power Administration - Desert Southwest Region
    "WAUW": "America/Denver",  # Western Area Power Administration - UGP West
}

ENGINEERED_X_VARIABLES_LEVELS = {
    "minimal": ["Hour_sin", "Hour_cos", "DOY_sin", "DOY_cos", "IsHoliday"],
    "medium": [
        "Hour_sin",
        "Hour_cos",
        "DOY_sin",
        "DOY_cos",
        "IsHoliday",
        "CoolDegC",
        "HeatDegC",
    ],
    "high": [
        "Hour_sin",
        "Hour_cos",
        "DOY_sin",
        "DOY_cos",
        "DOW_sin",
        "DOW_cos",
        "IsHoliday",
        "CoolDegC",
        "HeatDegC",
        "temperature_2m_roll_mean_24h",
        "temperature_2m_roll_mean_72h",
        "temperature_2m_x_specifichumidity_2m",
    ],
    "full": [
        "Hour_sin",
        "Hour_cos",
        "DOY_sin",
        "DOY_cos",
        "IsHoliday",
        "temperature_2m_sq",
        "CoolDegC",
        "HeatDegC",
        "DOW_sin",
        "DOW_cos",
        "temperature_2m_roll_mean_24h",
        "temperature_2m_roll_mean_72h",
        "specifichumidity_2m_roll_mean_24h",
        "specifichumidity_2m_roll_mean_72h",
        "temperature_2m_x_specifichumidity_2m",
        "temperature_2m_delta_24h",
        "temperature_2m_lag_24h",
        "temperature_2m_lag_48h",
    ],
}


def load_settings(config: WxDataConfig) -> dict[str, Any]:
    """Return normalized load settings from the run config."""

    settings = config.settings.get("load", {})
    return settings if isinstance(settings, dict) else {}


def local_timezone_for_region(region_code: object) -> str:
    """Return the representative local timezone for one BA region."""

    code = str(region_code).strip().upper()
    if code in BA_LOCAL_TIMEZONES:
        return BA_LOCAL_TIMEZONES[code]

    raise ValueError(
        f"No local timezone mapping is configured for BA {code}. "
        "Add it to BA_LOCAL_TIMEZONES."
    )


def load_local_timezone(config: WxDataConfig) -> str:
    """Return the timezone used for load local-calendar features."""

    settings = load_settings(config)
    region_code = settings.get("ba_code") or config.region_code
    return local_timezone_for_region(region_code)


def load_mode(config: WxDataConfig) -> str:
    """Return the configured load forecast mode."""

    return str(load_settings(config).get("mode", "tell")).lower()


def tell_training_years(config: WxDataConfig) -> tuple[int, ...]:
    """Return years required to build the TELL training/holdout table."""

    settings = load_settings(config)
    years = settings.get("tell_training_years", config.target_years)
    return tuple(sorted({int(year) for year in years}))


def include_tell_training_inputs(config: WxDataConfig) -> bool:
    """Whether data stages should stage extra TELL training inputs."""

    settings = load_settings(config)
    raw = settings.get("include_tell_training_inputs")
    if raw is None:
        return load_mode(config) == "tell"
    return bool(raw)


def load_input_years(config: WxDataConfig) -> tuple[int, ...]:
    """Return years needed by the load stage."""

    years = set(int(year) for year in config.target_years)
    if include_tell_training_inputs(config):
        years.update(tell_training_years(config))
    return tuple(sorted(years))


def tell_x_variables(config: WxDataConfig) -> list[str]:
    """Return TELL x variables implied by the load config."""

    settings = load_settings(config)
    explicit = settings.get("x_variables")
    if explicit:
        variables = [str(value) for value in explicit]
        _reject_legacy_x_variables(variables, field="load.x_variables")
        return variables

    base = [str(value) for value in settings.get("base_x_variables", BASE_X_VARIABLES)]
    _reject_legacy_x_variables(base, field="load.base_x_variables")
    level = settings.get("engineered_features", "none")
    if isinstance(level, bool):
        level_key = "high" if level else "none"
    else:
        level_key = str(level).lower()

    variables = list(base)
    if level_key not in {"", "none", "false", "off", "0"}:
        if level_key not in ENGINEERED_X_VARIABLES_LEVELS:
            raise ValueError(f"Unsupported load.engineered_features: {level}")
        variables.extend(ENGINEERED_X_VARIABLES_LEVELS[level_key])

    if settings.get("include_saturday_feature") and "IsSaturday" not in variables:
        variables.append("IsSaturday")
    if settings.get("include_sunday_feature") and "IsSunday" not in variables:
        variables.append("IsSunday")
    if settings.get("include_holiday_feature", True) and "IsHoliday" not in variables:
        variables.append("IsHoliday")

    deduped: list[str] = []
    for variable in variables:
        if variable not in deduped:
            deduped.append(variable)
    return deduped


def _reject_legacy_x_variables(variables: list[str], *, field: str) -> None:
    legacy = [variable for variable in variables if variable in LEGACY_X_VARIABLE_ALIASES]
    if not legacy:
        return
    replacements = ", ".join(
        f"{name}->{LEGACY_X_VARIABLE_ALIASES[name]}" for name in legacy
    )
    raise ValueError(
        f"Unsupported legacy predictor name(s) in {field}: {', '.join(legacy)}. "
        f"Use current wxdata names: {replacements}."
    )
