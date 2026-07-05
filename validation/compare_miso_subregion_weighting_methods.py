"""Compare MISO subregion weighted-CF methods without writing production data.

The current production method filters total-MISO site-CF H5 columns with the
H5 ``ba_code`` dataset. The appendix method filters the same H5 columns by
joining ``gids`` to the reviewed MISO subregion workbook. This script reports
whether those two masks, capacities, and weighted-CF series are equivalent.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

import h5py
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.artifacts import generator_set_label, site_cf_h5_path  # noqa: E402
from wxdata.batch import load_config_set  # noqa: E402
from wxdata.miso import MISO_RENEWABLE_SUBREGIONS, miso_site_map_path, miso_source_key, read_miso_site_map  # noqa: E402
from wxdata.sources import selections_for_year  # noqa: E402
from wxdata.weighted_cf import _cf_dataset_from_h5, _decode_strings, _source_for_kind, _weighted_average  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="BA or batch config containing MISO.")
    parser.add_argument("--years", help="comma/range filter, e.g. 2023 or 2000-2002,2099")
    parser.add_argument("--kind", choices=("wind", "solar", "both"), default="both")
    parser.add_argument("--atol", type=float, default=1e-10)
    parser.add_argument("--rtol", type=float, default=1e-9)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/validation/miso_subregion_weighting_method_parity.csv"),
    )
    return parser


def parse_years(raw: str | None) -> set[int] | None:
    if not raw:
        return None
    years: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            start, end = token.split("-", 1)
            years.update(range(int(start), int(end) + 1))
        else:
            years.add(int(token))
    return years


def selected_kinds(raw: str) -> tuple[str, ...]:
    return ("wind", "solar") if raw == "both" else (raw,)


def miso_config_from(path: Path):
    config_set = load_config_set(path)
    matches = [config for config in config_set.configs if config.region_code.upper() == "MISO"]
    if not matches:
        raise ValueError(f"{path} does not include a MISO config.")
    return matches[0]


def workbook_mask(
    *,
    config,
    selection,
    h5_file: h5py.File,
    kind: str,
    ba_code: str,
    site_map: pd.DataFrame,
) -> tuple[np.ndarray, str, str]:
    source = _source_for_kind(selection, kind)
    source_key = miso_source_key(source, selection, kind=kind)
    subset = site_map[
        (site_map["generator_set"] == generator_set_label(config))
        & (site_map["source_key"] == source_key)
    ].copy()
    if subset.empty:
        raise ValueError(f"No workbook rows for {generator_set_label(config)} {source_key}.")

    subset = subset.drop_duplicates(subset=["gid"], keep="last")
    gids = pd.Series(np.asarray(h5_file["gids"][:], dtype="int64"), name="gid")
    joined = pd.DataFrame({"gid": gids}).merge(
        subset[["gid", "ba_code"]],
        on="gid",
        how="left",
        sort=False,
    )
    missing = joined["ba_code"].fillna("").astype(str).str.strip().eq("")
    if missing.any():
        sample = ", ".join(str(value) for value in gids.loc[missing].head(5).tolist())
        raise ValueError(f"Workbook is missing {source_key} gids: {sample}")

    mask = joined["ba_code"].astype(str).str.strip().str.upper().eq(ba_code).to_numpy(dtype=bool)
    return mask, source, source_key


def h5_ba_mask(h5_file: h5py.File, ba_code: str) -> np.ndarray:
    if "ba_code" not in h5_file:
        raise KeyError("site-CF H5 has no ba_code dataset for the current production method.")
    return _decode_strings(h5_file["ba_code"][:]) == ba_code


def compare_one(
    *,
    config,
    selection,
    kind: str,
    ba_code: str,
    site_map: pd.DataFrame,
    atol: float,
    rtol: float,
) -> dict[str, Any]:
    source = _source_for_kind(selection, kind)
    cf_path = site_cf_h5_path(config, selection, kind=kind, source=source)
    base: dict[str, Any] = {
        "year": selection.year,
        "forecast_case": selection.forecast_case,
        "kind": kind,
        "source": source,
        "ba_code": ba_code,
        "site_cf_h5": str(cf_path),
        "status": "pending",
        "detail": "",
    }
    if not cf_path.exists():
        return {**base, "status": "missing_input", "detail": "Missing total-MISO site-CF H5."}

    try:
        with h5py.File(cf_path, "r") as h5_file:
            dataset_name = _cf_dataset_from_h5(h5_file, kind)
            weights = np.asarray(h5_file["nameplate_mw"][:], dtype=float)
            cf_matrix = np.asarray(h5_file[dataset_name][:], dtype=float)
            metadata_mask = h5_ba_mask(h5_file, ba_code)
            workbook_site_mask, _, source_key = workbook_mask(
                config=config,
                selection=selection,
                h5_file=h5_file,
                kind=kind,
                ba_code=ba_code,
                site_map=site_map,
            )

        metadata_cf = _weighted_average(cf_matrix[:, metadata_mask], weights[metadata_mask])
        workbook_cf = _weighted_average(cf_matrix[:, workbook_site_mask], weights[workbook_site_mask])
        if len(metadata_cf) != len(workbook_cf):
            max_abs_diff = float("nan")
            series_match = False
        else:
            diff = np.abs(metadata_cf - workbook_cf)
            max_abs_diff = float(np.nanmax(diff)) if len(diff) else 0.0
            series_match = bool(np.allclose(metadata_cf, workbook_cf, atol=atol, rtol=rtol, equal_nan=True))

        mask_match = bool(np.array_equal(metadata_mask, workbook_site_mask))
        metadata_capacity = float(np.nansum(weights[metadata_mask]))
        workbook_capacity = float(np.nansum(weights[workbook_site_mask]))
        capacity_diff = abs(metadata_capacity - workbook_capacity)
        capacity_match = bool(np.isclose(metadata_capacity, workbook_capacity, atol=atol, rtol=rtol))
        passed = mask_match and capacity_match and series_match
        return {
            **base,
            "source_key": source_key,
            "dataset": dataset_name,
            "metadata_site_count": int(metadata_mask.sum()),
            "workbook_site_count": int(workbook_site_mask.sum()),
            "metadata_capacity_mw": metadata_capacity,
            "workbook_capacity_mw": workbook_capacity,
            "capacity_abs_diff_mw": capacity_diff,
            "max_abs_cf_diff": max_abs_diff,
            "mask_match": mask_match,
            "capacity_match": capacity_match,
            "series_match": series_match,
            "status": "pass" if passed else "fail",
        }
    except Exception as exc:
        return {**base, "status": "error", "detail": str(exc)}


def compare_methods(
    *,
    config_path: Path,
    years: set[int] | None,
    kinds: tuple[str, ...],
    atol: float,
    rtol: float,
) -> pd.DataFrame:
    config = miso_config_from(config_path)
    map_path = miso_site_map_path(config)
    site_map = read_miso_site_map(map_path)
    rows: list[dict[str, Any]] = []
    for year in config.target_years:
        if years is not None and year not in years:
            continue
        for selection in selections_for_year(config.source_windows, year):
            for kind in kinds:
                for ba_code, _lrzs in MISO_RENEWABLE_SUBREGIONS:
                    rows.append(
                        compare_one(
                            config=config,
                            selection=selection,
                            kind=kind,
                            ba_code=ba_code,
                            site_map=site_map,
                            atol=atol,
                            rtol=rtol,
                        )
                    )
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame.insert(0, "config", str(config_path))
        frame.insert(1, "miso_site_map", str(map_path))
    return frame


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = compare_methods(
        config_path=args.config,
        years=parse_years(args.years),
        kinds=selected_kinds(args.kind),
        atol=args.atol,
        rtol=args.rtol,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(args.output, index=False)

    total = len(report)
    passed = int(report["status"].eq("pass").sum()) if total else 0
    failed = int(report["status"].ne("pass").sum()) if total else 0
    print(f"Wrote report to {args.output}")
    print(f"PASS rows: {passed}/{total}; non-pass rows: {failed}")
    if failed and total:
        print(report.loc[report["status"].ne("pass"), ["year", "kind", "ba_code", "status", "detail"]].head(20).to_string(index=False))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
