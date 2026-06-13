"""Small terminal progress helpers for long download stages."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


def format_duration(seconds: object) -> str:
    """Return a readable elapsed-time string."""

    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return ""
    if value < 60:
        return f"{value:,.1f}s"
    minutes, secs = divmod(value, 60)
    if minutes < 60:
        return f"{int(minutes)}m {secs:04.1f}s"
    hours, minutes = divmod(minutes, 60)
    return f"{int(hours)}h {int(minutes)}m {secs:04.1f}s"


def format_bytes(value: object) -> str:
    """Return a readable file size."""

    try:
        size = float(value)
    except (TypeError, ValueError):
        return ""
    units = ("B", "KB", "MB", "GB", "TB")
    for unit in units:
        if abs(size) < 1024.0 or unit == units[-1]:
            return f"{size:,.1f} {unit}" if unit != "B" else f"{int(size):,} {unit}"
        size /= 1024.0
    return ""


def format_variables(value: object) -> str:
    """Return a readable comma-separated variable list."""

    if value is None:
        return ""
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip()]
        return ", ".join(parts)
    if isinstance(value, Iterable):
        return ", ".join(str(part) for part in value)
    return str(value)


def print_file_start(
    stage: str,
    index: int,
    total: int,
    label: str,
    *,
    profile: str,
    reads: str,
    writes: str | Path,
    variables: object = None,
) -> None:
    """Print the start of one download file."""

    print(f"[{stage}] {index}/{total} START {label} [{profile or 'default'}]", flush=True)
    print(f"[{stage}]   reads:  {reads}", flush=True)
    variable_text = format_variables(variables)
    if variable_text:
        print(f"[{stage}]   reads variables: {variable_text}", flush=True)
    print(f"[{stage}]   writes: {writes}", flush=True)


def print_chunk(
    stage: str,
    label: str,
    chunk_index: int,
    chunk_total: int,
    *,
    start: int,
    end: int,
    total_points: int,
    elapsed_s: float | None = None,
) -> None:
    """Print progress within a large H5 file."""

    elapsed = format_duration(elapsed_s)
    suffix = f" elapsed={elapsed}" if elapsed else ""
    print(
        f"[{stage}] {label}: chunk {chunk_index}/{chunk_total} "
        f"points {start + 1}-{end} of {total_points}{suffix}",
        flush=True,
    )


def print_chunk_start(
    stage: str,
    label: str,
    chunk_index: int,
    chunk_total: int,
    *,
    start: int,
    end: int,
    total_points: int,
) -> None:
    """Print before a chunk starts reading from HSDS."""

    print(
        f"[{stage}] {label}: START chunk {chunk_index}/{chunk_total} "
        f"points {start + 1}-{end} of {total_points}",
        flush=True,
    )


def print_file_done(
    stage: str,
    index: int,
    total: int,
    row: dict[str, object],
    *,
    elapsed_s: float | None = None,
) -> None:
    """Print the final status for one download file."""

    status = str(row.get("status", "unknown")).upper()
    output = Path(str(row.get("output_h5", ""))).name
    details: list[str] = []
    if row.get("rows_written") not in (None, ""):
        details.append(f"rows={row['rows_written']}")
    if row.get("gids") not in (None, ""):
        details.append(f"points={row['gids']}")
    size = format_bytes(row.get("bytes"))
    if size:
        details.append(f"size={size}")
    if row.get("error"):
        details.append(f"error={row['error']}")
    elapsed = format_duration(elapsed_s)
    if elapsed:
        details.append(f"total={elapsed}")
    suffix = f" ({', '.join(details)})" if details else ""
    print(f"[{stage}] {index}/{total} {status} {output}{suffix}", flush=True)
