"""Write lightweight sanity reports for packaged BA load forecasts.

This script is intentionally separate from paper notebooks. It reads packaged
load CSVs, summarizes BA/year peaks, and flags remaining 2012-heavy maxima after
load-model changes.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


DEFAULT_LOAD_DIR = Path("paper_data") / "data" / "ba_load"
DEFAULT_OUTPUT_DIR = Path("validation_outputs") / "load_forecast_sanity"
DEFAULT_SOURCE_BUNDLE = "wtk_bchrrr_nsrdb"
DEFAULT_PERIOD_LABEL = "2007_2023"
SWPP_SPIKE_TIME_UTC = "2012-08-30T22:00:00Z"
WEATHER_COLUMNS = (
    "temperature_2m",
    "specifichumidity_2m",
    "windspeed_10m",
    "ghi",
    "relativehumidity_2m",
    "pressure_0m",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load-dir", type=Path, default=DEFAULT_LOAD_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--weather-dir", type=Path)
    parser.add_argument("--source-bundle", default=DEFAULT_SOURCE_BUNDLE)
    parser.add_argument("--period-label", default=DEFAULT_PERIOD_LABEL)
    parser.add_argument("--top-n", type=int, default=20)
    parser.add_argument("--ratio-warning-threshold", type=float, default=1.5)
    parser.add_argument("--swpp-spike-warning-mw", type=float, default=60000.0)
    return parser.parse_args()


def ba_from_load_path(path: Path, source_bundle: str, period_label: str) -> str | None:
    suffix = f"_{source_bundle}_{period_label}_load.csv"
    if not path.name.endswith(suffix):
        return None
    return path.name[: -len(suffix)]


def read_load_csv(path: Path, ba: str) -> pd.DataFrame:
    frame = pd.read_csv(path, usecols=["time_utc", "load_mw"])
    frame["ba_code"] = ba
    frame["time_utc"] = pd.to_datetime(frame["time_utc"], utc=True, errors="coerce")
    frame["load_mw"] = pd.to_numeric(frame["load_mw"], errors="coerce")
    frame = frame.dropna(subset=["time_utc", "load_mw"]).sort_values("time_utc")
    frame["year"] = frame["time_utc"].dt.year
    return frame


def load_frames(load_dir: Path, source_bundle: str, period_label: str) -> dict[str, pd.DataFrame]:
    if not load_dir.exists():
        raise FileNotFoundError(load_dir)
    frames: dict[str, pd.DataFrame] = {}
    for path in sorted(load_dir.glob("*_load.csv")):
        ba = ba_from_load_path(path, source_bundle, period_label)
        if ba is None:
            continue
        frames[ba] = read_load_csv(path, ba)
    if not frames:
        raise FileNotFoundError(
            f"No load files matching *_{source_bundle}_{period_label}_load.csv in {load_dir}"
        )
    return frames


def max_by_ba_year(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for ba, frame in frames.items():
        for year, group in frame.groupby("year", sort=True):
            if group.empty:
                continue
            peak = group.loc[group["load_mw"].idxmax()]
            rows.append(
                {
                    "ba_code": ba,
                    "year": int(year),
                    "max_load_mw": round(float(peak["load_mw"]), 6),
                    "max_load_utc": peak["time_utc"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "rows": int(len(group)),
                }
            )
    return pd.DataFrame(rows).sort_values(["ba_code", "year"]).reset_index(drop=True)


def all_time_max(max_by_year: pd.DataFrame, ratio_warning_threshold: float) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for ba, group in max_by_year.groupby("ba_code", sort=True):
        peak = group.loc[group["max_load_mw"].idxmax()]
        max_by_year_lookup = group.set_index("year")["max_load_mw"]
        max_2012 = max_by_year_lookup.get(2012)
        max_2023 = max_by_year_lookup.get(2023)
        ratio = (
            float(max_2012) / float(max_2023)
            if pd.notna(max_2012) and pd.notna(max_2023) and float(max_2023) != 0.0
            else pd.NA
        )
        rows.append(
            {
                "ba_code": ba,
                "all_time_max_year": int(peak["year"]),
                "all_time_max_utc": peak["max_load_utc"],
                "all_time_max_load_mw": peak["max_load_mw"],
                "max_2012_load_mw": max_2012 if pd.notna(max_2012) else pd.NA,
                "max_2023_load_mw": max_2023 if pd.notna(max_2023) else pd.NA,
                "max_2012_vs_2023_ratio": round(float(ratio), 6) if pd.notna(ratio) else pd.NA,
                "warn_all_time_max_2012": int(peak["year"]) == 2012,
                "warn_2012_gt_2023_by_threshold": bool(
                    pd.notna(ratio) and float(ratio) > ratio_warning_threshold
                ),
            }
        )
    return pd.DataFrame(rows).sort_values(["ba_code"]).reset_index(drop=True)


def read_weather_for_swpp(
    weather_dir: Path | None,
    source_bundle: str,
    period_label: str,
) -> pd.DataFrame | None:
    if weather_dir is None:
        return None
    path = weather_dir / f"SWPP_{source_bundle}_{period_label}_weather.csv"
    if not path.exists():
        return None
    available = pd.read_csv(path, nrows=0).columns
    usecols = ["time_utc", *[column for column in WEATHER_COLUMNS if column in available]]
    frame = pd.read_csv(path, usecols=usecols)
    frame["time_utc"] = pd.to_datetime(frame["time_utc"], utc=True, errors="coerce")
    return frame.dropna(subset=["time_utc"])


def swpp_top_load_hours(
    frames: dict[str, pd.DataFrame],
    weather_dir: Path | None,
    source_bundle: str,
    period_label: str,
    top_n: int,
) -> pd.DataFrame:
    if "SWPP" not in frames:
        return pd.DataFrame(columns=["ba_code", "time_utc", "load_mw", "year"])
    top = frames["SWPP"].nlargest(top_n, "load_mw").copy()
    weather = read_weather_for_swpp(weather_dir, source_bundle, period_label)
    if weather is not None:
        top = top.merge(weather, on="time_utc", how="left")
    top["time_utc"] = top["time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return top.reset_index(drop=True)


def summary_rows(
    all_time: pd.DataFrame,
    swpp_spike_value: object,
    ratio_warning_threshold: float,
    swpp_spike_warning_mw: float,
) -> pd.DataFrame:
    all_time_2012 = all_time.loc[all_time["warn_all_time_max_2012"], "ba_code"].tolist()
    ratio_warn = all_time.loc[all_time["warn_2012_gt_2023_by_threshold"], "ba_code"].tolist()
    rows = [
        {
            "check": "ba_count",
            "status": "info",
            "value": int(len(all_time)),
            "details": "Number of BA load files included in sanity report.",
        },
        {
            "check": "all_time_max_in_2012_count",
            "status": "warn" if all_time_2012 else "pass",
            "value": int(len(all_time_2012)),
            "details": ";".join(all_time_2012),
        },
        {
            "check": "max_2012_gt_2023_by_threshold_count",
            "status": "warn" if ratio_warn else "pass",
            "value": int(len(ratio_warn)),
            "details": f"threshold={ratio_warning_threshold}; bas={';'.join(ratio_warn)}",
        },
        {
            "check": "swpp_2012_08_30_22_load_mw",
            "status": (
                "warn"
                if pd.notna(swpp_spike_value) and float(swpp_spike_value) > swpp_spike_warning_mw
                else "pass"
            ),
            "value": swpp_spike_value,
            "details": f"warning_threshold_mw={swpp_spike_warning_mw}",
        },
    ]
    return pd.DataFrame(rows)


def swpp_load_at_spike_time(frames: dict[str, pd.DataFrame]) -> object:
    if "SWPP" not in frames:
        return pd.NA
    stamp = pd.Timestamp(SWPP_SPIKE_TIME_UTC)
    row = frames["SWPP"].loc[frames["SWPP"]["time_utc"].eq(stamp), "load_mw"]
    return float(row.iloc[0]) if not row.empty else pd.NA


def write_report(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def main() -> int:
    args = parse_args()
    weather_dir = args.weather_dir
    if weather_dir is None:
        candidate = args.load_dir.parent / "ba_weather"
        weather_dir = candidate if candidate.exists() else None

    frames = load_frames(args.load_dir, args.source_bundle, args.period_label)
    by_year = max_by_ba_year(frames)
    all_time = all_time_max(by_year, args.ratio_warning_threshold)
    swpp_top = swpp_top_load_hours(
        frames,
        weather_dir,
        args.source_bundle,
        args.period_label,
        args.top_n,
    )
    summary = summary_rows(
        all_time,
        swpp_load_at_spike_time(frames),
        args.ratio_warning_threshold,
        args.swpp_spike_warning_mw,
    )

    write_report(by_year, args.output_dir / "load_max_by_ba_year.csv")
    write_report(all_time, args.output_dir / "load_all_time_max_by_ba.csv")
    write_report(swpp_top, args.output_dir / "swpp_top_load_hours.csv")
    write_report(summary, args.output_dir / "load_sanity_summary.csv")

    print(f"Wrote load sanity reports to {args.output_dir}")
    for row in summary.to_dict("records"):
        print(f"{row['status'].upper()}: {row['check']} = {row['value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
