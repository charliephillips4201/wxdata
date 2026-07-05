"""Small terminal summaries for wxdata dry-runs and written files."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import h5py
import pandas as pd
import pyarrow.parquet as pq


def comma_join(values: object) -> str:
    """Return a readable comma-separated value list."""

    if values is None:
        return ""
    if isinstance(values, str):
        return values
    if isinstance(values, Iterable):
        return ", ".join(str(value) for value in values if str(value))
    return str(values)


def print_standard_plan(
    *,
    title: str,
    config_path: object,
    region_code: str,
    local_data_root: Path,
    manifest_path: Path | None,
    rows: list[dict[str, object]],
    years: set[int] | None = None,
    nothing_message: str = "Nothing was written. Add --execute to run this plan.",
) -> None:
    """Print one consistent dry-run structure for all pipeline stages."""

    print(title)
    print(f"  Config: {config_path}")
    print(f"  Region: {region_code}")
    print(f"  Local data root: {local_data_root}")
    if manifest_path is not None:
        print(f"  Manifest: {manifest_path}")
    planned_years = years or _years_from_rows(rows)
    if planned_years:
        label = "Year filter" if years else "Years"
        print(f"  {label}: {min(planned_years)}-{max(planned_years)} ({len(planned_years)} year(s))")
    print(f"  Files planned: {len(rows)}")
    for index, row in enumerate(rows, start=1):
        label = str(row.get("label") or _fallback_label(row))
        action = str(row.get("action") or row.get("status") or "create")
        print(f"  {index}. {label} [{action}]")
        _print_row_value(row, "inputs", "     inputs")
        if not row.get("inputs"):
            _print_row_value(row, "input_h5", "     inputs")
        _print_row_value(row, "reads", "     reads")
        _print_row_value(row, "resource_path", "     reads")
        _print_row_value(row, "mapping_csv", "     mapping")
        _print_row_value(row, "outputs", "     outputs")
        _print_row_value(row, "writes", "     writes")
        if not row.get("outputs") and not row.get("writes"):
            _print_row_value(row, "output_csv", "     writes")
            _print_row_value(row, "output_h5", "     writes")
        _print_row_value(row, "file_format", "     format")
        _print_row_value(row, "expected_columns", "     columns")
        _print_row_value(row, "expected_datasets", "     datasets")
        _print_row_value(row, "gids", "     gids")
        _print_row_value(row, "download_variables", "     reads variables")
        _print_row_value(row, "variables", "     writes variables")
    print(f"  {nothing_message}")


def print_written_manifest(manifest_path: Path, *, label: str) -> None:
    """Print the manifest location and concise summaries of rows it wrote."""

    print(f"Wrote {label} manifest to {manifest_path}")
    if not manifest_path.exists():
        return
    try:
        frame = pd.read_csv(manifest_path)
    except Exception:
        return
    output_columns = [column for column in ("output_csv", "output_h5", "output_parquet", "output_path") if column in frame.columns]
    for output_column in output_columns:
        for raw_path in frame[output_column].dropna().astype(str).drop_duplicates():
            if not raw_path:
                continue
            print_file_summary(Path(raw_path))


def print_file_summary(path: Path) -> None:
    """Print a compact summary for an existing CSV or H5 file."""

    if not path.exists():
        print(f"  Missing: {path}")
        return
    suffix = path.suffix.lower()
    if suffix == ".csv":
        _print_csv_summary(path)
    elif suffix in {".h5", ".hdf5"}:
        _print_h5_summary(path)
    elif suffix == ".parquet":
        _print_parquet_summary(path)
    else:
        print(f"  Wrote: {path}")


def _fallback_label(row: dict[str, object]) -> str:
    parts = [
        row.get("region_code"),
        row.get("kind") or row.get("technology"),
        row.get("source") or row.get("weather_source") or row.get("load_weather_source"),
        row.get("year"),
    ]
    return " ".join(str(part) for part in parts if part not in (None, ""))


def _years_from_rows(rows: list[dict[str, object]]) -> set[int]:
    out: set[int] = set()
    for row in rows:
        try:
            out.add(int(row["year"]))
        except Exception:
            continue
    return out


def _print_row_value(row: dict[str, object], key: str, label: str) -> None:
    value = row.get(key)
    if value in (None, "", []):
        return
    print(f"{label}: {comma_join(value)}")


def _print_csv_summary(path: Path) -> None:
    try:
        frame = pd.read_csv(path, nrows=5)
        row_count = sum(1 for _ in path.open("r", encoding="utf-8", errors="ignore")) - 1
        row_count = max(row_count, 0)
        print(f"  Wrote: {path}")
        print("    Format: csv")
        print(f"    Rows: {row_count}")
        print(f"    Columns: {', '.join(frame.columns)}")
    except Exception as exc:
        print(f"  Wrote: {path}")
        print(f"    Summary unavailable: {exc}")


def _print_h5_summary(path: Path) -> None:
    try:
        with h5py.File(path, "r") as h5_file:
            datasets = list(h5_file.keys())
            sites = _first_dataset_size(h5_file, ("gids", "meta", "nameplate_mw"))
            timesteps = _first_dataset_size(h5_file, ("time_utc", "time_index", "time"))
        print(f"  Wrote: {path}")
        print("    Format: h5")
        print(f"    Datasets: {', '.join(datasets)}")
        if sites is not None:
            print(f"    Sites: {sites}")
        if timesteps is not None:
            print(f"    Timesteps: {timesteps}")
    except Exception as exc:
        print(f"  Wrote: {path}")
        print(f"    Summary unavailable: {exc}")


def _print_parquet_summary(path: Path) -> None:
    try:
        metadata = pq.read_metadata(path)
        columns = pq.read_schema(path).names
        print(f"  Wrote: {path}")
        print("    Format: parquet")
        print(f"    Rows: {metadata.num_rows:,}")
        print(f"    Columns: {', '.join(columns)}")
    except Exception as exc:
        print(f"  Wrote: {path}")
        print(f"    Summary unavailable: {exc}")


def _first_dataset_size(h5_file: h5py.File, names: tuple[str, ...]) -> int | None:
    for name in names:
        if name in h5_file:
            dataset = h5_file[name]
            if dataset.shape:
                return int(dataset.shape[0])
    return None
