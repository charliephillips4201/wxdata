"""Time normalization helpers for hourly forecast data."""

from __future__ import annotations

from datetime import datetime, timezone


def is_leap_year(year: int) -> bool:
    """Return whether a year has Feb. 29."""

    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def expected_hour_count(year: int) -> int:
    """Expected hourly row count for a complete UTC year."""

    return 8784 if is_leap_year(year) else 8760


def parse_utc(value: str) -> datetime:
    """Parse a timestamp and return a timezone-aware UTC datetime."""

    cleaned = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_utc(value: str | datetime) -> str:
    """Format a timestamp as an ISO UTC string."""

    dt = parse_utc(value) if isinstance(value, str) else value.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def is_feb29(value: str | datetime) -> bool:
    """Return whether the timestamp falls on Feb. 29 UTC."""

    dt = parse_utc(value) if isinstance(value, str) else value.astimezone(timezone.utc)
    return dt.month == 2 and dt.day == 29

