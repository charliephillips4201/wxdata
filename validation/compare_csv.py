"""Compare two CSV files with schema checks before value checks."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare two CSV files for validation parity.")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--key-columns", default="time_utc")
    parser.add_argument("--atol", type=float, default=1e-6)
    parser.add_argument("--rtol", type=float, default=1e-9)
    parser.add_argument("--report", type=Path)
    return parser


def _split_columns(raw: str) -> list[str]:
    return [column.strip() for column in raw.split(",") if column.strip()]


def compare_csv(
    *,
    candidate: Path,
    reference: Path,
    key_columns: list[str],
    atol: float,
    rtol: float,
) -> tuple[bool, pd.DataFrame]:
    left = pd.read_csv(candidate)
    right = pd.read_csv(reference)
    rows: list[dict[str, object]] = []

    left_cols = list(left.columns)
    right_cols = list(right.columns)
    extra_left = [column for column in left_cols if column not in right_cols]
    extra_right = [column for column in right_cols if column not in left_cols]
    columns_ok = left_cols == right_cols
    rows.append(
        {
            "check": "columns",
            "status": "pass" if columns_ok else "fail",
            "detail": _extra_column_detail(extra_left, extra_right),
        }
    )
    rows.append({"check": "row_count", "status": "pass" if len(left) == len(right) else "fail"})

    missing_keys = [column for column in key_columns if column not in left.columns or column not in right.columns]
    if missing_keys:
        rows.append({"check": "key_columns", "status": "fail", "detail": ",".join(missing_keys)})
        return False, pd.DataFrame(rows)

    left = left.sort_values(key_columns).reset_index(drop=True)
    right = right.sort_values(key_columns).reset_index(drop=True)
    for column in key_columns:
        left[column] = _normalize_key_values(left[column])
        right[column] = _normalize_key_values(right[column])
    key_match = left.loc[:, key_columns].astype(str).equals(right.loc[:, key_columns].astype(str))
    rows.append({"check": "key_values", "status": "pass" if key_match else "fail"})

    shared_columns = [column for column in left.columns if column in right.columns and column not in key_columns]
    for column in shared_columns:
        left_num = pd.to_numeric(left[column], errors="coerce")
        right_num = pd.to_numeric(right[column], errors="coerce")
        if left_num.notna().any() or right_num.notna().any():
            ok = bool(np.allclose(left_num, right_num, atol=atol, rtol=rtol, equal_nan=True))
            max_abs = float(np.nanmax(np.abs(left_num - right_num))) if len(left_num) else 0.0
            rows.append(
                {
                    "check": f"numeric:{column}",
                    "status": "pass" if ok else "fail",
                    "max_abs_diff": max_abs,
                }
            )
        else:
            ok = left[column].fillna("").astype(str).equals(right[column].fillna("").astype(str))
            rows.append({"check": f"text:{column}", "status": "pass" if ok else "fail"})

    report = pd.DataFrame(rows)
    return bool(report["status"].eq("pass").all()), report


def _normalize_key_values(values: pd.Series) -> pd.Series:
    """Normalize datetimes when possible, otherwise compare text values."""

    parsed = pd.to_datetime(values, errors="coerce", utc=True)
    if parsed.notna().any():
        return parsed.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return values.fillna("").astype(str)


def _extra_column_detail(extra_left: list[str], extra_right: list[str]) -> str:
    parts = []
    if extra_left:
        parts.append("extra candidate columns: " + ",".join(extra_left))
    if extra_right:
        parts.append("extra reference columns: " + ",".join(extra_right))
    return "; ".join(parts)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ok, report = compare_csv(
        candidate=args.candidate,
        reference=args.reference,
        key_columns=_split_columns(args.key_columns),
        atol=args.atol,
        rtol=args.rtol,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        report.to_csv(args.report, index=False)
        print(f"Wrote report to {args.report}")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
