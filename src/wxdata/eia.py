"""EIA-930 actuals download adapter."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from wxdata.config import WxDataConfig
from wxdata.load_settings import include_tell_training_inputs, load_settings, tell_training_years
from wxdata.secrets import resolve_api_key


FUEL_TYPE_ENDPOINT = "https://api.eia.gov/v2/electricity/rto/fuel-type-data/data/"
REGION_DATA_ENDPOINT = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
PAGE_LENGTH = 5000
REQUEST_TIMEOUT_S = 60
MAX_RETRIES = 3
RETRY_BACKOFF_S = 2.0
REQUEST_PAUSE_S = 0.1


@dataclass(frozen=True)
class EiaActualSpec:
    """How one actuals series is requested from EIA."""

    kind: str
    endpoint: str
    facet_name: str
    facet_value: str
    output_column: str


ACTUAL_SPECS = {
    "wind": EiaActualSpec("wind", FUEL_TYPE_ENDPOINT, "fueltype", "WND", "wind_actual_mw"),
    "solar": EiaActualSpec("solar", FUEL_TYPE_ENDPOINT, "fueltype", "SUN", "solar_actual_mw"),
    "load": EiaActualSpec("load", REGION_DATA_ENDPOINT, "type", "D", "load_actual_mw"),
}


def case_bounds(year: int) -> tuple[str, str]:
    """Return inclusive EIA hourly bounds for a year."""

    return (f"{int(year)}-01-01T00", f"{int(year)}-12-31T23")


def full_hourly_index(start: str, end: str) -> pd.DatetimeIndex:
    """Build a complete UTC hourly index for output alignment."""

    return pd.date_range(
        start=pd.Timestamp(start, tz="UTC"),
        end=pd.Timestamp(end, tz="UTC"),
        freq="h",
    )


def request_json(
    session: requests.Session,
    endpoint: str,
    params: list[tuple[str, object]],
) -> dict[str, Any]:
    """Request JSON from EIA with small retry handling."""

    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = session.get(endpoint, params=params, timeout=REQUEST_TIMEOUT_S)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise RuntimeError("EIA response was not a JSON object.")
            return payload
        except Exception as exc:  # pragma: no cover - network/HTTP path
            last_error = exc
            if attempt >= MAX_RETRIES:
                break
            time.sleep(RETRY_BACKOFF_S * attempt)
    if last_error is None:
        raise RuntimeError("Unknown EIA request failure.")
    raise last_error


def fetch_all_pages(
    session: requests.Session,
    *,
    spec: EiaActualSpec,
    region_code: str,
    year: int,
    api_key: str,
) -> list[dict[str, object]]:
    """Fetch every EIA result page for one actuals series."""

    start, end = case_bounds(year)
    rows: list[dict[str, object]] = []
    offset = 0

    while True:
        params: list[tuple[str, object]] = [
            ("frequency", "hourly"),
            ("data[0]", "value"),
            (f"facets[{spec.facet_name}][]", spec.facet_value),
            ("facets[respondent][]", region_code),
            ("start", start),
            ("end", end),
            ("sort[0][column]", "period"),
            ("sort[0][direction]", "asc"),
            ("offset", offset),
            ("length", PAGE_LENGTH),
            ("api_key", api_key),
        ]
        payload = request_json(session, spec.endpoint, params)
        page = payload.get("response", {}).get("data", [])
        if not page:
            break
        if not isinstance(page, list):
            raise RuntimeError("EIA response data field was not a list.")
        rows.extend(page)
        offset += PAGE_LENGTH
        time.sleep(REQUEST_PAUSE_S)

    return rows


def rows_to_hourly_frame(
    rows: list[dict[str, object]],
    *,
    start: str,
    end: str,
    output_column: str,
) -> pd.DataFrame:
    """Convert EIA rows to a complete hourly UTC frame."""

    if rows:
        df = pd.DataFrame(
            {
                "time_utc": [row.get("period") for row in rows],
                output_column: [row.get("value") for row in rows],
            }
        )
        df["time_utc"] = pd.to_datetime(df["time_utc"], errors="coerce", utc=True)
        df[output_column] = pd.to_numeric(df[output_column], errors="coerce")
        df = df.dropna(subset=["time_utc"])
        df = df.sort_values("time_utc").drop_duplicates(subset=["time_utc"], keep="last")
    else:
        df = pd.DataFrame(columns=["time_utc", output_column])

    full_index = full_hourly_index(start, end)
    df = df.set_index("time_utc").reindex(full_index).rename_axis("time_utc").reset_index()
    df["time_utc"] = df["time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return df


def actuals_output_path(config: WxDataConfig, kind: str, year: int) -> Path:
    """Return the external output path for one actuals CSV."""

    return config.paths["actuals"] / "eia930" / f"{config.region_code}_{kind}_{year}.csv"


def manifest_path(config: WxDataConfig) -> Path:
    """Return the EIA actuals manifest path."""

    return config.paths["manifests"] / f"{config.region_code}_eia930_actuals_manifest.csv"


def actual_kinds(config: WxDataConfig) -> tuple[str, ...]:
    """Read requested actuals kinds from config."""

    actuals = config.settings.get("actuals", {})
    if isinstance(actuals, dict) and "fuels" in actuals:
        raw = actuals["fuels"]
        if raw in (None, ""):
            return ()
        if isinstance(raw, str):
            return (raw.lower(),)
        return tuple(str(value).lower() for value in raw)
    return ("load", "wind", "solar")


def actual_requests(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
) -> list[tuple[int, str, str]]:
    """Return (year, kind, purpose) actuals requests for target and TELL input years."""

    requests_seen: dict[tuple[int, str], str] = {}
    for year in config.target_years:
        if years is not None and int(year) not in years:
            continue
        for kind in actual_kinds(config):
            requests_seen[(int(year), kind)] = "target"

    actuals_source = str(load_settings(config).get("actuals_source", "")).lower()
    uses_eia_training_load = actuals_source != "compiled_inputs"
    if include_tell_training_inputs(config) and uses_eia_training_load:
        for year in tell_training_years(config):
            if years is not None and int(year) not in years:
                continue
            key = (int(year), "load")
            requests_seen[key] = (
                "target,tell_training" if key in requests_seen else "tell_training"
            )

    return [
        (year, kind, purpose)
        for (year, kind), purpose in sorted(requests_seen.items(), key=lambda item: item[0])
    ]


def planned_eia_actuals(
    config: WxDataConfig,
    *,
    years: set[int] | None = None,
) -> list[dict[str, object]]:
    """Return the EIA actuals CSVs that a download command would touch."""

    rows: list[dict[str, object]] = []
    for year, kind, purpose in actual_requests(config, years=years):
        spec = ACTUAL_SPECS.get(kind)
        out_path = actuals_output_path(config, kind, year)
        action = "overwrite" if out_path.exists() else "create"
        rows.append(
            {
                "label": f"{config.region_code} {kind} actuals {year}",
                "region_code": config.region_code,
                "year": year,
                "kind": kind,
                "purpose": purpose,
                "reads": spec.endpoint if spec else "unsupported actuals kind",
                "writes": str(out_path),
                "output_csv": str(out_path),
                "file_format": "csv",
                "expected_columns": ("time_utc", spec.output_column if spec else "value"),
                "action": action if spec else "missing input",
            }
        )
    return rows


def download_eia_actuals(
    config: WxDataConfig,
    *,
    api_key: str | None = None,
    years: set[int] | None = None,
) -> Path:
    """Download configured EIA-930 actuals and write a manifest."""

    resolved_key = resolve_api_key(config, "eia", explicit=api_key, env_var="EIA_API_KEY")
    if not resolved_key:
        raise RuntimeError(
            "EIA API key is not set. Add it to ignored configs/local.yaml as "
            "api_keys.eia, or set EIA_API_KEY."
        )

    manifest_rows: list[dict[str, object]] = []
    with requests.Session() as session:
        for year, kind, purpose in actual_requests(config, years=years):
            spec = ACTUAL_SPECS.get(kind)
            if spec is None:
                manifest_rows.append(
                    {
                        "region_code": config.region_code,
                        "year": year,
                        "kind": kind,
                        "purpose": purpose,
                        "status": "skipped",
                        "raw_rows": 0,
                        "rows_written": 0,
                        "non_missing_hours": 0,
                        "missing_hours": 0,
                        "output_csv": "",
                        "error": f"unsupported actuals kind: {kind}",
                    }
                )
                continue
            start, end = case_bounds(year)
            out_path = actuals_output_path(config, kind, year)
            row: dict[str, object] = {
                "region_code": config.region_code,
                "year": year,
                "kind": kind,
                "purpose": purpose,
                "status": "pending",
                "raw_rows": 0,
                "rows_written": 0,
                "non_missing_hours": 0,
                "missing_hours": 0,
                "output_csv": str(out_path),
                "error": "",
            }
            try:
                raw_rows = fetch_all_pages(
                    session,
                    spec=spec,
                    region_code=config.region_code,
                    year=year,
                    api_key=resolved_key,
                )
                df = rows_to_hourly_frame(
                    raw_rows,
                    start=start,
                    end=end,
                    output_column=spec.output_column,
                )
                out_path.parent.mkdir(parents=True, exist_ok=True)
                df.to_csv(out_path, index=False)
                row["status"] = "ok" if raw_rows else "no_data"
                row["raw_rows"] = len(raw_rows)
                row["rows_written"] = len(df)
                row["non_missing_hours"] = int(df[spec.output_column].notna().sum())
                row["missing_hours"] = int(df[spec.output_column].isna().sum())
            except Exception as exc:  # pragma: no cover - network/HTTP path
                row["status"] = "error"
                row["error"] = str(exc)
            manifest_rows.append(row)

    manifest = manifest_path(config)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(manifest_rows).to_csv(manifest, index=False)

    errors = [row for row in manifest_rows if row["status"] == "error"]
    if errors:
        raise RuntimeError(f"EIA actuals download had {len(errors)} error(s). See {manifest}.")
    return manifest
