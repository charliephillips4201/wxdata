"""Create a simple full-flow validation ledger.

This script does not create data. It writes CSV/text files that help track a
large validation run before you launch expensive load or CF calculations.
"""

from __future__ import annotations

import argparse
from importlib import metadata
from pathlib import Path
import platform
import sys
from typing import Any

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wxdata.ba_weather import planned_load_weather_aggregation  # noqa: E402
from wxdata.config import load_config, load_county_weather_config  # noqa: E402
from wxdata.county_weather import planned_county_weather_downloads  # noqa: E402
from wxdata.load import planned_load_forecasts  # noqa: E402
from wxdata.rev_cf import planned_site_cf  # noqa: E402
from wxdata.site_weather import planned_site_weather_downloads  # noqa: E402
from wxdata.weighted_cf import planned_weighted_cf  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write full-flow validation planning files.")
    parser.add_argument(
        "--config",
        type=Path,
        action="append",
        default=[],
        help="BA validation config. Pass once per config.",
    )
    parser.add_argument(
        "--redownload-config",
        type=Path,
        action="append",
        default=[],
        help="validation config used only for focused site-weather redownload checks",
    )
    parser.add_argument("--county-config", type=Path, help="optional national county-weather config")
    parser.add_argument("--output-dir", type=Path, default=Path("reports/validation/full_flow"))
    parser.add_argument(
        "--reference-root",
        type=Path,
        default=Path(r"C:\wxdata_local\wxdata"),
        help="root containing migrated/reference files",
    )
    return parser


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ";".join(_as_text(item) for item in value)
    return str(value)


def _output_path(row: dict[str, Any]) -> str:
    for key in ("output_csv", "output_h5", "output_path", "path"):
        if row.get(key):
            return str(row[key])
    return ""


def _input_paths(row: dict[str, Any]) -> str:
    values: list[str] = []
    for key in ("inputs", "input_path", "input_h5", "resource_path"):
        raw = row.get(key)
        if raw is None or raw == "":
            continue
        if isinstance(raw, (list, tuple, set)):
            values.extend(str(value) for value in raw)
        else:
            values.append(str(raw))
    return ";".join(dict.fromkeys(values))


def _reference_path(candidate_path: str, candidate_root: Path, reference_root: Path) -> str:
    if not candidate_path:
        return ""
    if candidate_root.resolve() == reference_root.resolve():
        return ""
    path = Path(candidate_path)
    try:
        rel = path.resolve().relative_to(candidate_root.resolve())
    except ValueError:
        return ""
    return str(reference_root / rel)


def _input_status(input_paths: str) -> str:
    if not input_paths:
        return ""
    local_paths = [path for path in input_paths.split(";") if path and not _is_remote_resource(path)]
    if not local_paths:
        return "remote resource"
    missing = [path for path in local_paths if path and not Path(path).exists()]
    return "missing input" if missing else "inputs exist"


def _is_remote_resource(path: str) -> bool:
    text = str(path).strip().replace("\\", "/")
    return text.startswith("/nrel/") or text.startswith("http://") or text.startswith("https://")


def _reference_status(reference_path: str) -> str:
    if not reference_path:
        return ""
    return "reference exists" if Path(reference_path).exists() else "missing reference"


def _source_key(row: dict[str, Any]) -> str:
    return str(
        row.get("source")
        or row.get("weather_source")
        or row.get("load_weather_source")
        or ""
    )


def _row(
    *,
    stage: str,
    config_path: Path,
    candidate_root: Path,
    reference_root: Path,
    row: dict[str, Any],
) -> dict[str, object]:
    output = _output_path(row)
    inputs = _input_paths(row)
    reference = _reference_path(output, candidate_root, reference_root)
    return {
        "stage": stage,
        "config": str(config_path),
        "region_code": row.get("region_code", ""),
        "year": row.get("year", ""),
        "forecast_case": row.get("forecast_case", ""),
        "kind": row.get("kind") or row.get("technology") or "",
        "source_key": _source_key(row),
        "action": row.get("action", ""),
        "input_paths": inputs,
        "input_status": _input_status(inputs),
        "candidate_path": output,
        "reference_path": reference,
        "reference_status": _reference_status(reference),
        "file_format": row.get("file_format", ""),
        "expected_columns": _as_text(row.get("expected_columns")),
        "expected_datasets": _as_text(row.get("expected_datasets")),
        "notes": "",
    }


def _append_stage_rows(
    rows: list[dict[str, object]],
    *,
    stage: str,
    config_path: Path,
    candidate_root: Path,
    reference_root: Path,
    planned_rows: list[dict[str, Any]],
) -> None:
    for planned_row in planned_rows:
        rows.append(
            _row(
                stage=stage,
                config_path=config_path,
                candidate_root=candidate_root,
                reference_root=reference_root,
                row=planned_row,
            )
        )


def build_run_manifest(
    *,
    configs: list[Path],
    redownload_configs: list[Path],
    county_config: Path | None,
    reference_root: Path,
) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    if county_config:
        county = load_county_weather_config(county_config)
        _append_stage_rows(
            rows,
            stage="county_weather_download",
            config_path=county_config,
            candidate_root=county.local_data_root,
            reference_root=reference_root,
            planned_rows=planned_county_weather_downloads(county),
        )

    for config_path in configs:
        config = load_config(config_path)
        candidate_root = config.local_data_root
        for stage, planned_rows in (
            ("ba_weather", planned_load_weather_aggregation(config)),
            ("load", planned_load_forecasts(config)),
            ("site_cf", planned_site_cf(config)),
            ("ba_cf", planned_weighted_cf(config)),
        ):
            _append_stage_rows(
                rows,
                stage=stage,
                config_path=config_path,
                candidate_root=candidate_root,
                reference_root=reference_root,
                planned_rows=planned_rows,
            )
    for config_path in redownload_configs:
        config = load_config(config_path)
        _append_stage_rows(
            rows,
            stage="site_weather_redownload",
            config_path=config_path,
            candidate_root=config.local_data_root,
            reference_root=reference_root,
            planned_rows=planned_site_weather_downloads(config),
        )
    return pd.DataFrame(rows)


def _result_summary_template(manifest: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "stage",
        "region_code",
        "year",
        "kind",
        "source_key",
        "candidate_path",
        "reference_path",
        "comparison_status",
        "difference_category",
        "max_abs_diff",
        "report_path",
        "notes",
    ]
    if manifest.empty:
        return pd.DataFrame(columns=columns)
    out = manifest.loc[
        manifest["candidate_path"].astype(str).ne("")
        & manifest["reference_path"].astype(str).ne(""),
        ["stage", "region_code", "year", "kind", "source_key", "candidate_path", "reference_path"],
    ].copy()
    for column in columns:
        if column not in out.columns:
            out[column] = ""
    return out[columns]


def _expected_differences() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "difference_category": "precision_only",
                "stage": "ba_weather/site_weather/site_cf/ba_cf",
                "scope": "small numeric or metadata precision differences",
                "expected_reason": "H5 weather arrays are float32 while CSV calculations use pandas/float64.",
                "review_rule": "Accept only if max differences are tiny and paths/settings are correct.",
            },
            {
                "difference_category": "expected_wxdata_improvement",
                "stage": "load",
                "scope": "load forecasts affected by cleaned training rows",
                "expected_reason": "wxdata applies the intended load outlier cleaning before TELL training.",
                "review_rule": "Accept only after confirming BA-weather inputs and model settings match.",
            },
            {
                "difference_category": "environment_mismatch",
                "stage": "site_cf/ba_cf",
                "scope": "solar CF compared with migrated PIE outputs",
                "expected_reason": "current wxdata reV/PySAM PvWattsv8 can differ from the original PIE validation environment.",
                "review_rule": "Accept only if weather arrays and SAM JSON are verified and current wxdata output is reproducible.",
            },
            {
                "difference_category": "real_bug",
                "stage": "any",
                "scope": "wrong path, missing source key, missing required rows, or unexplained large difference",
                "expected_reason": "not expected",
                "review_rule": "Fix before promoting candidate outputs.",
            },
        ]
    )


def _package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "not installed"


def _environment_text() -> str:
    packages = [
        "wxdata",
        "NREL-reV",
        "NREL-PySAM",
        "tell",
        "pandas",
        "numpy",
        "h5py",
        "h5pyd",
        "scipy",
        "scikit-learn",
    ]
    lines = [
        f"python: {sys.version}",
        f"executable: {sys.executable}",
        f"platform: {platform.platform()}",
        "",
        "packages:",
    ]
    lines.extend(f"  {name}: {_package_version(name)}" for name in packages)
    return "\n".join(lines) + "\n"


def write_outputs(
    *,
    manifest: pd.DataFrame,
    output_dir: Path,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "run_manifest": output_dir / "run_manifest.csv",
        "result_summary": output_dir / "result_summary_template.csv",
        "expected_differences": output_dir / "expected_differences.csv",
        "environment": output_dir / "environment.txt",
    }
    manifest.to_csv(paths["run_manifest"], index=False)
    _result_summary_template(manifest).to_csv(paths["result_summary"], index=False)
    _expected_differences().to_csv(paths["expected_differences"], index=False)
    paths["environment"].write_text(_environment_text(), encoding="utf-8")
    return paths


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    manifest = build_run_manifest(
        configs=args.config,
        redownload_configs=args.redownload_config,
        county_config=args.county_config,
        reference_root=args.reference_root,
    )
    paths = write_outputs(manifest=manifest, output_dir=args.output_dir)
    print(f"Wrote run manifest: {paths['run_manifest']} ({len(manifest)} rows)")
    print(f"Wrote result template: {paths['result_summary']}")
    print(f"Wrote expected differences: {paths['expected_differences']}")
    print(f"Wrote environment snapshot: {paths['environment']}")
    if not manifest.empty:
        missing_inputs = int(manifest["input_status"].eq("missing input").sum())
        missing_refs = int(manifest["reference_status"].eq("missing reference").sum())
        print(f"Rows with missing inputs: {missing_inputs}")
        print(f"Rows with missing references: {missing_refs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
