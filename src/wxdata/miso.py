"""MISO renewable subregion mapping helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pandas as pd

from wxdata.artifacts import generator_set_label, regridded_source_slug
from wxdata.config import WxDataConfig, resolve_config_path
from wxdata.sources import SourceSelection


MISO_LRZ_COL = "miso_lrz"
MISO_RENEWABLE_SUBREGIONS = (
    ("MISO_0001", ("LRZ1",)),
    ("MISO_0004", ("LRZ4",)),
    ("MISO_0006", ("LRZ6",)),
    ("MISO_0027", ("LRZ2", "LRZ7")),
    ("MISO_0035", ("LRZ3", "LRZ5")),
    ("MISO_8910", ("LRZ8", "LRZ9", "LRZ10")),
)
MISO_SITE_MAP_COLUMNS = (
    "generator_set",
    "source_key",
    "gid",
    "lat",
    "lon",
    "miso_lrz",
    "ba_code",
    "ba_number",
    "assignment_method",
    "notes",
)


def normalize_miso_lrz(value: object) -> str:
    text = str(value).strip().upper()
    if not text or text == "NAN":
        return ""
    digits = "".join(ch for ch in text if ch.isdigit())
    return f"LRZ{digits}" if digits else text


def ba_code_for_miso_lrz(value: object) -> str:
    lrz = normalize_miso_lrz(value)
    if not lrz:
        return ""
    for ba_code, lrz_values in MISO_RENEWABLE_SUBREGIONS:
        if lrz in lrz_values:
            return ba_code
    return ""


def ba_number_for_ba_code(value: object) -> str:
    text = str(value).strip().upper()
    if not text.startswith("MISO_"):
        return ""
    return text.rsplit("_", 1)[-1]


def miso_site_map_path(config: WxDataConfig) -> Path:
    settings = config.settings.get("renewables", {})
    settings = settings if isinstance(settings, dict) else {}
    raw = settings.get("miso_site_map")
    if raw:
        return resolve_config_path(config, raw)
    generator_set = generator_set_label(config)
    return config.paths["inputs_root"] / "miso_subregions" / f"{generator_set}_miso_subregions.xlsx"


def miso_source_key(
    source: str,
    selection: SourceSelection | None = None,
    *,
    kind: str | None = None,
) -> str:
    climate_model = selection.climate_model if selection else None
    source_label = selection.source_label if selection else None
    source_key = regridded_source_slug(source, climate_model, source_label=source_label)
    if kind and str(source).strip().lower().startswith("sup3rcc") and not source_label:
        return f"sup3rcc_{kind}_{source_key.removeprefix('sup3rcc_')}"
    return source_key


def read_miso_site_map(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Missing MISO renewable subregion spreadsheet: {path}")
    if path.suffix.lower() in {".xlsx", ".xls"}:
        try:
            frame = pd.read_excel(path, sheet_name="mapping", dtype=str).fillna("")
        except PermissionError as exc:
            raise PermissionError(
                f"Could not read {path}. Close the spreadsheet in Excel/LibreOffice "
                "and rerun the command."
            ) from exc
    else:
        frame = pd.read_csv(path, dtype=str).fillna("")
    missing = [column for column in MISO_SITE_MAP_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    frame = frame.loc[:, list(MISO_SITE_MAP_COLUMNS)].copy()
    frame["generator_set"] = frame["generator_set"].astype(str).str.strip()
    frame["source_key"] = frame["source_key"].astype(str).str.strip()
    frame["gid"] = pd.to_numeric(frame["gid"], errors="coerce").astype("Int64")
    frame = frame.dropna(subset=["gid"]).copy()
    frame["miso_lrz"] = frame["miso_lrz"].map(normalize_miso_lrz)
    frame["ba_code"] = frame["ba_code"].astype(str).str.strip().str.upper()
    frame["ba_number"] = frame["ba_number"].astype(str).str.strip()
    missing_values: list[str] = []
    for column in ("generator_set", "source_key", "ba_code", "ba_number"):
        if frame[column].eq("").any():
            missing_values.append(column)
    if missing_values:
        raise ValueError(f"{path} has blank required values in columns: {', '.join(missing_values)}")
    return frame.copy()


def _first_existing_column(frame: pd.DataFrame, names: Iterable[str]) -> str | None:
    lower_lookup = {column.lower(): column for column in frame.columns}
    for name in names:
        if name in frame.columns:
            return name
        match = lower_lookup.get(name.lower())
        if match:
            return match
    return None


def apply_miso_site_map(
    frame: pd.DataFrame,
    *,
    config: WxDataConfig,
    source: str,
    selection: SourceSelection | None,
    gid_col: str,
    kind: str | None = None,
) -> pd.DataFrame:
    """Apply the editable MISO gid-to-subregion map to a regridded frame."""

    if config.region_code.upper() != "MISO":
        return frame

    out = frame.copy()
    if MISO_LRZ_COL not in out.columns:
        out[MISO_LRZ_COL] = ""
    out[MISO_LRZ_COL] = out[MISO_LRZ_COL].map(normalize_miso_lrz)

    map_path = miso_site_map_path(config)
    site_map = read_miso_site_map(map_path)
    source_key = miso_source_key(source, selection, kind=kind)
    subset = site_map[
        (site_map["generator_set"] == generator_set_label(config))
        & (site_map["source_key"] == source_key)
    ].copy()
    if subset.empty:
        raise ValueError(f"No MISO renewable subregion rows for {generator_set_label(config)} {source_key}.")
    subset = subset.drop_duplicates(subset=["gid"], keep="last")
    gid_values = pd.to_numeric(out[gid_col], errors="coerce").astype("Int64")
    joined = pd.DataFrame({"_gid": gid_values}, index=out.index).merge(
        subset[["gid", "miso_lrz", "ba_code", "ba_number"]],
        left_on="_gid",
        right_on="gid",
        how="left",
    )
    missing_gid = joined["ba_code"].fillna("").astype(str).str.strip().eq("")
    if missing_gid.any():
        joined_gids = pd.Series(gid_values.to_numpy(), index=joined.index)
        sample = ", ".join(str(value) for value in joined_gids.loc[missing_gid].dropna().head(5).tolist())
        raise ValueError(
            f"{map_path} is missing MISO renewable subregion rows for {source_key} gids: {sample}"
        )
    for column in ("miso_lrz", "ba_code", "ba_number"):
        mapped = joined[column].fillna("").astype(str).to_numpy()
        if column not in out.columns:
            out[column] = ""
        out[column] = pd.Series(mapped, index=out.index)

    out[MISO_LRZ_COL] = out[MISO_LRZ_COL].map(normalize_miso_lrz)
    if "ba_code" not in out.columns:
        out["ba_code"] = ""
    if "ba_number" not in out.columns:
        out["ba_number"] = ""
    out["ba_code"] = out["ba_code"].fillna("").astype(str).str.strip().str.upper()
    out["ba_number"] = out["ba_number"].fillna("").astype(str).str.strip()
    return out
