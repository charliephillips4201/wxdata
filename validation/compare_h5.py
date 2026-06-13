"""Compare two H5 files with dataset checks before value checks."""

from __future__ import annotations

import argparse
from pathlib import Path
import warnings

import h5py
import numpy as np
import pandas as pd


OPTIONAL_LEGACY_DATASETS = {
    "ba_code",
    "ba_number",
    "country",
    "county_fips",
    "domain_flag",
    "miso_lrz",
    "offshore",
    "state_fips",
    "state_name",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare two H5 files for validation parity.")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--atol", type=float, default=1e-6)
    parser.add_argument("--rtol", type=float, default=1e-9)
    parser.add_argument("--report", type=Path)
    return parser


def _dataset_names(h5_file: h5py.File) -> list[str]:
    return sorted(name for name, value in h5_file.items() if isinstance(value, h5py.Dataset))


def _as_array(dataset: h5py.Dataset) -> np.ndarray:
    values = dataset[()]
    if getattr(values, "dtype", None) is not None and values.dtype.kind == "S":
        return values.astype(str)
    return values


def _decode_value(value: object) -> object:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, np.bytes_):
        return bytes(value).decode("utf-8", errors="replace")
    if hasattr(value, "item"):
        return value.item()
    return value


def _normalize_time_array(values: np.ndarray) -> np.ndarray | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            parsed = pd.to_datetime(values.astype(str), errors="raise", utc=True)
    except Exception:
        return None
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ").to_numpy(dtype=str)


def _context_value(h5_file: h5py.File, name: str, index: int) -> object:
    if name not in h5_file:
        return ""
    values = h5_file[name]
    if index >= len(values):
        return ""
    return _decode_value(values[index])


def _compare_arrays(
    left: np.ndarray,
    right: np.ndarray,
    *,
    atol: float,
    rtol: float,
    left_h5: h5py.File,
) -> tuple[bool, dict[str, object]]:
    if left.shape != right.shape:
        return False, {"detail": f"shape {left.shape} != {right.shape}"}
    if left.dtype.kind in {"S", "U", "O"} and right.dtype.kind in {"S", "U", "O"}:
        left_time = _normalize_time_array(left)
        right_time = _normalize_time_array(right)
        if left_time is not None and right_time is not None:
            ok = np.array_equal(left_time, right_time)
            return ok, {"detail": "" if ok else "normalized time values differ"}
    if left.dtype.kind in {"f", "i", "u"} or right.dtype.kind in {"f", "i", "u"}:
        ok = bool(np.allclose(left, right, atol=atol, rtol=rtol, equal_nan=True))
        if ok:
            return True, {"detail": ""}
        diff = np.asarray(left, dtype=float) - np.asarray(right, dtype=float)
        abs_diff = np.abs(diff)
        if abs_diff.size == 0:
            return False, {"detail": "numeric values differ but array is empty"}
        flat_index = int(np.nanargmax(abs_diff))
        worst_index = tuple(int(value) for value in np.unravel_index(flat_index, abs_diff.shape))
        detail: dict[str, object] = {
            "detail": f"max_abs_diff={float(abs_diff[worst_index])}",
            "max_abs_diff": float(abs_diff[worst_index]),
            "worst_index": str(worst_index),
            "candidate_value": float(np.asarray(left, dtype=float)[worst_index]),
            "reference_value": float(np.asarray(right, dtype=float)[worst_index]),
        }
        if len(worst_index) >= 1:
            detail["worst_time_utc"] = _context_value(left_h5, "time_utc", worst_index[0])
        if len(worst_index) >= 2:
            detail["worst_gid"] = _context_value(left_h5, "gids", worst_index[1])
        return False, detail
    ok = np.array_equal(left.astype(str), right.astype(str))
    return ok, {"detail": "" if ok else "text values differ"}


def compare_h5(candidate: Path, reference: Path, *, atol: float, rtol: float) -> tuple[bool, pd.DataFrame]:
    rows: list[dict[str, object]] = []
    with h5py.File(candidate, "r") as left_h5, h5py.File(reference, "r") as right_h5:
        left_names = _dataset_names(left_h5)
        right_names = _dataset_names(right_h5)
        candidate_only = sorted(set(left_names) - set(right_names))
        reference_only = sorted(set(right_names) - set(left_names))
        nonlegacy_missing = [name for name in reference_only if name not in OPTIONAL_LEGACY_DATASETS]
        status = "pass"
        if candidate_only or nonlegacy_missing:
            status = "fail"
        elif reference_only:
            status = "warn"
        rows.append(
            {
                "check": "datasets",
                "status": status,
                "detail": (
                    ""
                    if status == "pass"
                    else f"candidate_only={candidate_only}; reference_only={reference_only}"
                ),
            }
        )
        for name in sorted(set(left_names).intersection(right_names)):
            ok, detail = _compare_arrays(
                _as_array(left_h5[name]),
                _as_array(right_h5[name]),
                atol=atol,
                rtol=rtol,
                left_h5=left_h5,
            )
            rows.append({"check": f"dataset:{name}", "status": "pass" if ok else "fail", **detail})
    report = pd.DataFrame(rows)
    return not bool(report["status"].eq("fail").any()), report


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ok, report = compare_h5(args.candidate, args.reference, atol=args.atol, rtol=args.rtol)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        report.to_csv(args.report, index=False)
        print(f"Wrote report to {args.report}")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
