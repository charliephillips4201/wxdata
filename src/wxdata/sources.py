"""Forecast source-case resolution."""

from __future__ import annotations

from dataclasses import dataclass

from typing import TYPE_CHECKING

from wxdata.config import SourceWindow

if TYPE_CHECKING:
    from wxdata.config import WxDataConfig


@dataclass(frozen=True)
class SourceSelection:
    """The source metadata attached to an output year."""

    year: int
    forecast_case: str
    wind_source: str
    solar_source: str
    load_weather_source: str
    scenario: str
    climate_model: str | None = None
    source_label: str | None = None
    hsds_profile: str | None = None

    @property
    def weather_source(self) -> str:
        """Combined source label for provenance and output paths."""

        parts = [
            f"wind-{self.wind_source}",
            f"solar-{self.solar_source}",
            f"load-{self.load_weather_source}",
        ]
        if self.climate_model:
            parts.append(f"climate-{self.climate_model}")
        if self.source_label:
            parts.append(f"label-{self.source_label}")
        return "_".join(part.replace("/", "_") for part in parts)


def expand_source_windows(windows: list[SourceWindow] | tuple[SourceWindow, ...]) -> list[SourceSelection]:
    """Expand possibly overlapping source windows into per-year selections."""

    selections: list[SourceSelection] = []
    for window in windows:
        for year in window.years:
            selections.append(
                SourceSelection(
                    year=year,
                    forecast_case=window.forecast_case,
                    wind_source=window.wind_source,
                    solar_source=window.solar_source,
                    load_weather_source=window.load_weather_source,
                    scenario=window.scenario,
                    climate_model=window.climate_model,
                    source_label=window.source_label,
                    hsds_profile=window.hsds_profile,
                )
            )
    return selections


def selections_for_year(
    windows: list[SourceWindow] | tuple[SourceWindow, ...],
    year: int,
) -> list[SourceSelection]:
    """Return all source selections that apply to a year, preserving overlaps."""

    return [selection for selection in expand_source_windows(windows) if selection.year == year]


def weather_selections(config: "WxDataConfig") -> list[SourceSelection]:
    """Return source selections needed by weather and load-weather stages."""

    from wxdata.load_settings import load_input_years

    selections: list[SourceSelection] = []
    missing: list[int] = []
    for year in load_input_years(config):
        year_selections = selections_for_year(config.source_windows, year)
        if not year_selections:
            missing.append(year)
        selections.extend(year_selections)
    if missing:
        raise ValueError(
            "No forecast_cases source window covers load/weather input year(s): "
            + ", ".join(str(year) for year in missing)
        )
    return selections
