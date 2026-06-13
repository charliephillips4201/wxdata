"""Compare candidate/reference files listed in a validation run manifest."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from validation.compare_csv import compare_csv  # noqa: E402
from validation.compare_h5 import compare_h5  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare files listed in run_manifest.csv.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reports-dir", type=Path, required=True)
    parser.add_argument("--atol", type=float, default=1e-6)
    parser.add_argument("--rtol", type=float, default=1e-9)
    return parser


def _truthy_path(value: object) -> Path | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return Path(text) if text else None


def _max_abs_diff(report: pd.DataFrame) -> float | str:
    if "max_abs_diff" not in report.columns:
        return ""
    values = pd.to_numeric(report["max_abs_diff"], errors="coerce").dropna()
    return float(values.max()) if not values.empty else ""


def _metadata_precision_only(stage: str, report: pd.DataFrame) -> bool:
    if stage != "site_weather_redownload":
        return False
    failed = report.loc[report["status"].eq("fail"), "check"].astype(str).tolist()
    allowed = {
        "dataset:latitude",
        "dataset:longitude",
        "dataset:nameplate_mw",
        "dataset:elevation",
        "dataset:timezone",
    }
    if not failed or any(check not in allowed for check in failed):
        return False
    values = pd.to_numeric(report.get("max_abs_diff", pd.Series(dtype=float)), errors="coerce").dropna()
    return bool(values.empty or values.max() <= 1e-4)


def _difference_category(
    ok: bool,
    stage: str,
    kind: str,
    source_key: str,
    report: pd.DataFrame,
) -> str:
    if ok:
        return "exact_or_within_tolerance"
    if _metadata_precision_only(stage, report):
        return "precision_only_candidate"
    if stage in {"site_cf", "ba_cf"} and kind == "solar":
        return "environment_mismatch_candidate"
    if stage == "load":
        return "expected_wxdata_improvement_candidate"
    return "needs_review"


def _report_path(reports_dir: Path, row: pd.Series, suffix: str) -> Path:
    region = str(row.get("region_code") or "CONUS")
    stage = str(row.get("stage") or "stage")
    year = str(row.get("year") or "year")
    kind = str(row.get("kind") or "data")
    source = str(row.get("source_key") or "source").replace("/", "_")
    filename = f"{stage}_{region}_{kind}_{source}_{year}{suffix}"
    return reports_dir / stage / filename


def compare_manifest(
    *,
    manifest_path: Path,
    output_path: Path,
    reports_dir: Path,
    atol: float,
    rtol: float,
) -> pd.DataFrame:
    manifest = pd.read_csv(manifest_path)
    rows: list[dict[str, object]] = []
    for _, row in manifest.iterrows():
        candidate = _truthy_path(row.get("candidate_path"))
        reference = _truthy_path(row.get("reference_path"))
        base = {
            "stage": row.get("stage", ""),
            "region_code": row.get("region_code", ""),
            "year": row.get("year", ""),
            "kind": row.get("kind", ""),
            "source_key": row.get("source_key", ""),
            "candidate_path": str(candidate) if candidate else "",
            "reference_path": str(reference) if reference else "",
            "comparison_status": "",
            "difference_category": "",
            "max_abs_diff": "",
            "report_path": "",
            "notes": "",
        }
        if not candidate or not reference:
            base["comparison_status"] = "not_applicable"
            base["difference_category"] = "missing_reference_path"
            rows.append(base)
            continue
        if not candidate.exists():
            base["comparison_status"] = "not_run"
            base["difference_category"] = "missing_candidate"
            rows.append(base)
            continue
        if not reference.exists():
            base["comparison_status"] = "not_run"
            base["difference_category"] = "missing_reference"
            rows.append(base)
            continue
        try:
            if candidate.suffix.lower() == ".csv":
                ok, report = compare_csv(
                    candidate=candidate,
                    reference=reference,
                    key_columns=["time_utc"],
                    atol=atol,
                    rtol=rtol,
                )
                report_path = _report_path(reports_dir, row, ".csv")
            elif candidate.suffix.lower() in {".h5", ".hdf5"}:
                ok, report = compare_h5(candidate, reference, atol=atol, rtol=rtol)
                report_path = _report_path(reports_dir, row, ".csv")
            else:
                base["comparison_status"] = "not_run"
                base["difference_category"] = "unsupported_format"
                rows.append(base)
                continue
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report.to_csv(report_path, index=False)
            base["comparison_status"] = "pass" if ok else "fail"
            base["difference_category"] = _difference_category(
                ok,
                str(row.get("stage") or ""),
                str(row.get("kind") or ""),
                str(row.get("source_key") or ""),
                report,
            )
            base["max_abs_diff"] = _max_abs_diff(report)
            base["report_path"] = str(report_path)
        except Exception as exc:
            base["comparison_status"] = "error"
            base["difference_category"] = "comparison_error"
            base["notes"] = str(exc)
        rows.append(base)
    result = pd.DataFrame(rows)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output_path, index=False)
    return result


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = compare_manifest(
        manifest_path=args.manifest,
        output_path=args.output,
        reports_dir=args.reports_dir,
        atol=args.atol,
        rtol=args.rtol,
    )
    print(f"Wrote result summary: {args.output} ({len(result)} rows)")
    print(result.groupby(["comparison_status", "difference_category"]).size().to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
