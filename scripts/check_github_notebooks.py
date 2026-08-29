"""Validate the GitHub notebook companion before committing or publishing it."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
PAPER_ROOT = REPO_ROOT / "paper_data"
DATA_ROOT = PAPER_ROOT / "data"
MANIFEST_ROOT = PAPER_ROOT / "manifests"

DOI = "10.5281/zenodo.21844870"
HISTORICAL_DATASET = "wtk_bchrrr_nsrdb_2007_2023"
TAIESM_DATASET = "taiesm1_historical_ssp245_v022_2000_2099"

CANONICAL_NOTEBOOKS = {
    "data_flow": (
        "county_weather_point_selection.ipynb",
        "county_hsds_download_and_ba_weather_aggregation.ipynb",
        "tell_load_forecast_data_flow.ipynb",
        "eia860_regridding_methodology.ipynb",
        "site_cf_generation_ba_weighting_validation.ipynb",
        "ba_scenario_metrics_generation.ipynb",
        "ba_stress_event_catalog.ipynb",
        "state_load_generation.ipynb",
    ),
    "validation": (
        "all_ba_2023_load_forecast_validation.ipynb",
        "miso_subregion_load_forecast_validation.ipynb",
        "miso_wind_solar_load_validation.ipynb",
        "state_historical_taiesm_validation.ipynb",
    ),
    "analysis": (
        "miso_load_duration_curve.ipynb",
        "pairwise_pooling_heatmap.ipynb",
        "ba_state_figure_10_11.ipynb",
        "plot_satellite_and_reanalysis.ipynb",
        "state_seasonal_risk_hours.ipynb",
    ),
}

SUPPORT_INPUT_GROUPS = {
    "upstream notices": ("README.md", 1),
    "load-weather source periods": ("load_weather_source_periods_2007_2023.csv", 1),
    "county weather provenance": ("county_weather_provenance/**/*", 11),
    "EIA-860 2024 raw workbooks": ("eia860_2024_raw/*.xlsx", 2),
    "EIA-860 2024 MISO subregion workbook": (
        "eia860_2024_regridded_points/eia860_2024_operable_miso_subregions.xlsx",
        1,
    ),
    "EIA-860 2022 regridded points": ("eia860_2022_regridded_points/*", 3),
    "EIA-860 validation CF": ("eia860_2022_validation_cf/*.csv", 4),
    "GCAM-USA demand": ("gcam_usa/*.csv", 8),
    "raw load actuals": ("load_actuals/*.csv", 8),
    "cleaned 2023 load actuals": ("load_actuals_cleaned_2023/*.csv", 58),
    "load-forecast validation": ("load_forecast_validation/**/*.csv", 7),
    "net-load loss assumptions": ("net_load_loss_assumptions/*.csv", 2),
    "static population": ("population/static_county_population_2020_2000_2099.csv", 1),
    "renewable actuals": ("renewable_actuals/*.csv", 4),
    "SAM configurations": ("sam_configs/*.json", 2),
}

REQUIRED_MANIFESTS = (
    "ba_scenario_metric_metadata_manifest_wtk_bchrrr_nsrdb_2007_2023.csv",
    "eia860_2022_operable_capacity_manifest.csv",
    "pooled_region_scenario_metric_metadata_manifest_wtk_bchrrr_nsrdb_2007_2023.csv",
)

REQUIRED_PRODUCT_DIRS = (
    "ba_load",
    "ba_weather",
    "ba_wind_cf",
    "ba_solar_cf",
    "ba_scenario_metrics",
    "ba_stress_event_catalog",
    "pooled_scenario_metrics",
    "pooled_stress_event_catalog",
    "state_load",
    "state_weather",
    "state_wind_cf",
    "state_solar_cf",
    "state_scenario_metrics",
    "state_stress_event_catalog",
)

PERSONAL_PATH_PATTERNS = (
    re.compile(r"(?i)[A-Z]:[\\/](?:Users|wxdata_local)[\\/]"),
    re.compile(r"/(?:Users|home)/[^/\s]+/"),
)
CREDENTIAL_PATTERNS = (
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|password|token)\b\s*[=:]\s*[rubf]*"
        r"[\"'][^\"']{8,}[\"']"
    ),
)
TEXT_INPUT_SUFFIXES = {".csv", ".json", ".md", ".txt", ".yaml", ".yml"}


@dataclass(frozen=True)
class NotebookSummary:
    path: Path
    cells: int
    executed_cells: int
    saved_outputs: int
    output_bytes: int


def canonical_paths() -> list[Path]:
    return [
        PAPER_ROOT / category / name
        for category, names in CANONICAL_NOTEBOOKS.items()
        for name in names
    ]


def inspect_notebook(path: Path) -> tuple[NotebookSummary | None, list[str]]:
    errors: list[str] = []
    if not path.is_file():
        return None, [f"missing canonical notebook: {path.relative_to(REPO_ROOT)}"]
    try:
        notebook = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return None, [f"invalid notebook JSON: {path.relative_to(REPO_ROOT)}: {error}"]

    if int(notebook.get("nbformat", 0)) < 4 or not isinstance(notebook.get("cells"), list):
        errors.append(f"unexpected notebook structure: {path.relative_to(REPO_ROOT)}")
    cells = notebook.get("cells", [])
    executed = 0
    output_count = 0
    output_bytes = 0
    searchable: list[str] = []
    for cell in cells:
        source = "".join(cell.get("source", []))
        searchable.append(source)
        if cell.get("cell_type") != "code":
            continue
        if cell.get("execution_count") is not None:
            executed += 1
        outputs = cell.get("outputs", [])
        output_count += len(outputs)
        serialized = json.dumps(outputs, ensure_ascii=False)
        output_bytes += len(serialized.encode("utf-8"))
        searchable.append(serialized)

    text = "\n".join(searchable)
    relative = path.relative_to(REPO_ROOT)
    if any(pattern.search(text) for pattern in PERSONAL_PATH_PATTERNS):
        errors.append(f"personal path in notebook source or output: {relative}")
    if any(pattern.search(text) for pattern in CREDENTIAL_PATTERNS):
        errors.append(f"credential-like value in notebook source or output: {relative}")
    if path.stat().st_size >= 50 * 1024 * 1024:
        errors.append(f"notebook is unexpectedly large (>=50 MB): {relative}")

    return (
        NotebookSummary(
            path=path,
            cells=len(cells),
            executed_cells=executed,
            saved_outputs=output_count,
            output_bytes=output_bytes,
        ),
        errors,
    )


def support_input_files() -> tuple[list[Path], list[str]]:
    root = DATA_ROOT / "source_inputs"
    files: set[Path] = set()
    errors: list[str] = []
    for label, (pattern, minimum) in SUPPORT_INPUT_GROUPS.items():
        matches = sorted(path for path in root.glob(pattern) if path.is_file())
        if len(matches) < minimum:
            errors.append(
                f"support-input group {label!r} has {len(matches)} file(s); expected at least {minimum}"
            )
        files.update(matches)
    return sorted(files), errors


def required_manifest_files() -> tuple[list[Path], list[str]]:
    paths = [MANIFEST_ROOT / name for name in REQUIRED_MANIFESTS]
    errors = [
        f"missing required analysis manifest: {path.relative_to(REPO_ROOT)}"
        for path in paths
        if not path.is_file()
    ]
    return paths, errors


def inspect_publishable_text(paths: list[Path]) -> list[str]:
    """Scan text inputs and documentation for local paths or secret-like values."""
    errors: list[str] = []
    for path in paths:
        if not path.is_file() or path.suffix.lower() not in TEXT_INPUT_SUFFIXES:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"publishable text is not UTF-8: {path.relative_to(REPO_ROOT)}")
            continue
        relative = path.relative_to(REPO_ROOT)
        if any(pattern.search(content) for pattern in PERSONAL_PATH_PATTERNS):
            errors.append(f"personal path in publishable text: {relative}")
        if any(pattern.search(content) for pattern in CREDENTIAL_PATTERNS):
            errors.append(f"credential-like value in publishable text: {relative}")
    return errors


def is_ignored(path: Path) -> bool:
    relative = path.relative_to(REPO_ROOT).as_posix()
    result = subprocess.run(
        ["git", "check-ignore", "-q", "--", relative],
        cwd=REPO_ROOT,
        check=False,
    )
    return result.returncode == 0


def is_tracked(path: Path) -> bool:
    relative = path.relative_to(REPO_ROOT).as_posix()
    result = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", relative],
        cwd=REPO_ROOT,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def check_git_boundary(
    publishable_files: list[Path], *, require_tracked: bool
) -> list[str]:
    errors: list[str] = []
    for path in publishable_files:
        if path.exists() and is_ignored(path):
            errors.append(f"GitHub companion file is ignored: {path.relative_to(REPO_ROOT)}")
        if require_tracked and path.exists() and not is_tracked(path):
            errors.append(f"GitHub companion file is not tracked: {path.relative_to(REPO_ROOT)}")

    local_only_checks = (
        DATA_ROOT / HISTORICAL_DATASET / "ba_load" / "example.csv",
        DATA_ROOT / TAIESM_DATASET / "state_load" / "example.parquet",
        DATA_ROOT / "source_inputs" / "county_weather_validation_h5" / "example.h5",
        PAPER_ROOT / "notebook_outputs" / "example.csv",
        PAPER_ROOT / "data_flow" / "outputs" / "example.csv",
        PAPER_ROOT / "validation" / "outputs" / "example.png",
        PAPER_ROOT / "analysis" / "outputs" / "example.png",
    )
    for path in local_only_checks:
        if not is_ignored(path):
            errors.append(f"local-only path is not ignored: {path.relative_to(REPO_ROOT)}")
    return errors


def check_zenodo_data(*, required: bool) -> tuple[str, list[str]]:
    missing: list[str] = []
    for dataset in (HISTORICAL_DATASET, TAIESM_DATASET):
        dataset_root = DATA_ROOT / dataset
        if not dataset_root.is_dir():
            missing.append(str(dataset_root.relative_to(REPO_ROOT)))
            continue
        for product in REQUIRED_PRODUCT_DIRS:
            product_root = dataset_root / product
            if not product_root.is_dir() or not any(product_root.iterdir()):
                missing.append(str(product_root.relative_to(REPO_ROOT)))
    if not missing:
        return "present", []
    if required:
        return "missing", [f"missing required Zenodo data path: {path}" for path in missing]
    return "not required for GitHub-only check", []


def tracked_large_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=REPO_ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    paths = [Path(value.decode()) for value in result.stdout.split(b"\0") if value]
    findings = []
    for relative in paths:
        path = REPO_ROOT / relative
        if path.is_file() and path.stat().st_size >= 95 * 1024 * 1024:
            findings.append(f"tracked file is >=95 MB: {relative.as_posix()}")
    return findings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-data",
        action="store_true",
        help="Fail unless both extracted Zenodo dataset trees are present.",
    )
    parser.add_argument(
        "--require-tracked",
        action="store_true",
        help="Fail unless every canonical notebook and support file is tracked by Git.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    errors: list[str] = []
    summaries: list[NotebookSummary] = []
    for path in canonical_paths():
        summary, findings = inspect_notebook(path)
        errors.extend(findings)
        if summary is not None:
            summaries.append(summary)

    support_files, support_errors = support_input_files()
    manifests, manifest_errors = required_manifest_files()
    errors.extend(support_errors)
    errors.extend(manifest_errors)

    documentation = [
        PAPER_ROOT / "README.md",
        DATA_ROOT / "README.md",
        PAPER_ROOT / "documentation" / "START_HERE.md",
        PAPER_ROOT / "documentation" / "NOTEBOOK_INPUTS.md",
        PAPER_ROOT / "documentation" / "RELEASE_CONTENTS.md",
    ]
    publishable = [*canonical_paths(), *support_files, *manifests, *documentation]
    errors.extend(inspect_publishable_text([*support_files, *manifests, *documentation]))
    errors.extend(check_git_boundary(publishable, require_tracked=args.require_tracked))
    errors.extend(tracked_large_files())
    zenodo_status, zenodo_errors = check_zenodo_data(required=args.require_data)
    errors.extend(zenodo_errors)

    notebook_bytes = sum(summary.path.stat().st_size for summary in summaries)
    output_bytes = sum(summary.output_bytes for summary in summaries)
    support_bytes = sum(path.stat().st_size for path in support_files)
    print(f"Canonical notebooks: {len(summaries)}/17 ({notebook_bytes / 1024**2:.2f} MB)")
    print(f"Embedded notebook outputs: {output_bytes / 1024**2:.2f} MB")
    print(f"GitHub support inputs: {len(support_files)} files ({support_bytes / 1024**2:.2f} MB)")
    print(f"Required analysis manifests: {sum(path.is_file() for path in manifests)}/3")
    print(f"Zenodo data trees: {zenodo_status} (DOI {DOI})")
    if errors:
        print(f"FAILED with {len(errors)} finding(s):")
        for error in errors:
            print(f"- {error}")
        return 1
    print("GitHub notebook companion check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
