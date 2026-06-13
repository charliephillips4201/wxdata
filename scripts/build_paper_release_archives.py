"""Build Zenodo-ready ZIP bundles for the paper companion dataset."""

from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path
import zipfile


BUNDLES: dict[str, tuple[str, ...]] = {
    "wxdata_paper_docs_manifests_notebooks_2007_2023.zip": (
        "README.md",
        "DATA_DICTIONARY.md",
        "SCENARIO_DICTIONARY.md",
        "SOURCES.md",
        "paper_crosswalk.csv",
        "manifests",
        "notebooks",
    ),
    "ba_load_2007_2023.zip": ("data/ba_load_2007_2023",),
    "ba_weather_2007_2023.zip": ("data/ba_weather_2007_2023",),
    "ba_wind_cf_2007_2023.zip": ("data/ba_wind_cf_2007_2023",),
    "ba_solar_cf_2007_2023.zip": ("data/ba_solar_cf_2007_2023",),
    "ba_net_load_scenarios_2007_2023.zip": ("data/ba_net_load_scenarios_2007_2023",),
    "source_inputs_and_provenance_2007_2023.zip": ("data/source_inputs",),
}

REQUIRED_MANIFESTS = (
    "dataset_manifest.csv",
    "source_file_manifest.csv",
    "checksums_sha256.csv",
    "package_validation_report.csv",
    "eia860_2024_operable_capacity_manifest.csv",
    "eia860_2022_operable_capacity_manifest.csv",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper-data-root", default="paper_data")
    parser.add_argument("--output-dir", default="release/paper_data_2007_2023")
    parser.add_argument(
        "--compression",
        choices=("deflated", "stored"),
        default="deflated",
        help="Use stored for a faster but larger local test archive.",
    )
    parser.add_argument("--compresslevel", type=int, default=6)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--skip-smoke-test", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    paper_data_root = Path(args.paper_data_root).resolve()
    output_dir = Path(args.output_dir).resolve()
    validate_package_inputs(paper_data_root)
    output_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, object]] = []
    for zip_name, members in BUNDLES.items():
        zip_path = output_dir / zip_name
        if zip_path.exists() and not args.overwrite:
            raise SystemExit(f"{zip_path} already exists. Add --overwrite to replace it.")
        files = bundle_files(paper_data_root, members)
        if not files:
            raise SystemExit(f"No files found for {zip_name}.")
        write_zip(zip_path, paper_data_root, files, args.compression, args.compresslevel)
        bad_member = "" if args.skip_smoke_test else smoke_test_zip(zip_path)
        rows.append(
            {
                "zip_file": zip_path.name,
                "sha256": sha256(zip_path),
                "bytes": zip_path.stat().st_size,
                "member_count": len(files),
                "smoke_test": "skipped" if args.skip_smoke_test else ("pass" if not bad_member else "fail"),
                "bad_member": bad_member,
            }
        )

    checksum_path = output_dir / "zip_checksums_sha256.csv"
    write_csv(checksum_path, rows)
    validation_path = output_dir / "release_validation_report.csv"
    write_csv(validation_path, release_validation_rows(output_dir, rows))

    print(f"Wrote {len(BUNDLES)} ZIP bundle(s) to {output_dir}")
    print(f"Wrote ZIP checksums to {checksum_path}")
    print(f"Wrote release validation report to {validation_path}")
    return 0


def validate_package_inputs(paper_data_root: Path) -> None:
    if not paper_data_root.exists():
        raise SystemExit(f"Missing package root: {paper_data_root}")
    missing: list[Path] = []
    for zip_name, members in BUNDLES.items():
        for member in members:
            path = paper_data_root / member
            if not path.exists():
                missing.append(path)
    for manifest in REQUIRED_MANIFESTS:
        path = paper_data_root / "manifests" / manifest
        if not path.exists():
            missing.append(path)
    if missing:
        details = "\n".join(str(path) for path in missing)
        raise SystemExit(f"Missing required package inputs:\n{details}")


def bundle_files(paper_data_root: Path, members: tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    for member in members:
        path = paper_data_root / member
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(child for child in path.rglob("*") if child.is_file()))
    return sorted(dict.fromkeys(files))


def write_zip(
    zip_path: Path,
    paper_data_root: Path,
    files: list[Path],
    compression: str,
    compresslevel: int,
) -> None:
    method = zipfile.ZIP_DEFLATED if compression == "deflated" else zipfile.ZIP_STORED
    kwargs = {"compression": method, "allowZip64": True}
    if method == zipfile.ZIP_DEFLATED:
        kwargs["compresslevel"] = compresslevel
    with zipfile.ZipFile(zip_path, "w", **kwargs) as archive:
        for path in files:
            archive.write(path, arcname=Path("paper_data") / path.relative_to(paper_data_root))


def smoke_test_zip(zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path) as archive:
        bad_member = archive.testzip()
    return bad_member or ""


def release_validation_rows(output_dir: Path, checksum_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    zip_files = sorted(path.name for path in output_dir.glob("*.zip"))
    rows.append(
        {
            "check": "expected_zip_count",
            "status": "pass" if len(zip_files) == len(BUNDLES) else "fail",
            "observed": len(zip_files),
            "expected": len(BUNDLES),
            "details": "|".join(zip_files),
        }
    )
    rows.append(
        {
            "check": "zenodo_file_count_under_100",
            "status": "pass" if len(zip_files) + 2 < 100 else "fail",
            "observed": len(zip_files) + 2,
            "expected": "<100",
            "details": "ZIP bundles plus zip_checksums_sha256.csv and release_validation_report.csv.",
        }
    )
    missing_checksum = sorted(set(zip_files) - {str(row["zip_file"]) for row in checksum_rows})
    rows.append(
        {
            "check": "all_zips_have_sha256",
            "status": "pass" if not missing_checksum else "fail",
            "observed": len(zip_files) - len(missing_checksum),
            "expected": len(zip_files),
            "details": "|".join(missing_checksum),
        }
    )
    failed_smoke = [str(row["zip_file"]) for row in checksum_rows if row.get("smoke_test") == "fail"]
    rows.append(
        {
            "check": "zip_smoke_tests",
            "status": "pass" if not failed_smoke else "fail",
            "observed": len(checksum_rows) - len(failed_smoke),
            "expected": len(checksum_rows),
            "details": "|".join(failed_smoke),
        }
    )
    notebook_output_members = notebook_output_zip_members(output_dir)
    rows.append(
        {
            "check": "no_notebook_outputs_in_zips",
            "status": "pass" if not notebook_output_members else "fail",
            "observed": len(notebook_output_members),
            "expected": 0,
            "details": summarize_members(notebook_output_members),
        }
    )
    return rows


def notebook_output_zip_members(output_dir: Path) -> list[str]:
    members: list[str] = []
    for zip_path in sorted(output_dir.glob("*.zip")):
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.namelist():
                normalized = member.replace("\\", "/")
                if normalized.startswith("paper_data/notebook_outputs/"):
                    members.append(f"{zip_path.name}:{member}")
    return members


def summarize_members(members: list[str], limit: int = 20) -> str:
    if len(members) <= limit:
        return "|".join(members)
    shown = "|".join(members[:limit])
    return f"{shown}|... {len(members) - limit} more"


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
