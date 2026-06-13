"""Renewable regridding map helpers for the paper notebooks."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

import numpy as np
import pandas as pd


TECHNOLOGY_BY_SOURCE = {
    "bchrrr": "Onshore Wind Turbine",
    "wtk": "Onshore Wind Turbine",
    "nsrdb": "Solar Photovoltaic",
}


def _read_frame(frame_or_path: pd.DataFrame | Path | str) -> pd.DataFrame:
    if isinstance(frame_or_path, pd.DataFrame):
        return frame_or_path.copy()
    return pd.read_csv(frame_or_path)


def source_columns(frame: pd.DataFrame, source: str) -> dict[str, str]:
    """Return source-prefixed gid/nameplate/lat/lon columns for a regridded file."""

    source = str(source).strip().lower()
    candidates = {
        "gid": (f"{source}_gid", "gid", "resource_gid", "hsds_gid", "sc_point_gid"),
        "nameplate": (
            f"{source}_nameplate",
            f"{source}_nameplate_mw",
            "nameplate_mw",
            "nameplate",
            "capacity_mw",
            "capacity",
        ),
        "lat": (f"{source}_lat", "grid_lat", "lat", "latitude"),
        "lon": (f"{source}_lon", "grid_lon", "lon", "longitude"),
    }
    lower_to_original = {column.lower(): column for column in frame.columns}
    out: dict[str, str] = {}
    for key, options in candidates.items():
        column = next((option for option in options if option in frame.columns), None)
        if column is None:
            column = next((lower_to_original[option.lower()] for option in options if option.lower() in lower_to_original), None)
        if column is None:
            raise ValueError(f"Could not find {key} column for source {source!r}.")
        out[key] = column
    return out


def load_regridded_nameplate_weights(
    regridded_csv: pd.DataFrame | Path | str,
    *,
    source: str,
    technology: str | None = None,
) -> pd.DataFrame:
    """Load final regridded points and compute normalized nameplate weights."""

    frame = _read_frame(regridded_csv)
    columns = source_columns(frame, source)
    out = pd.DataFrame(
        {
            "source": str(source).strip().lower(),
            "technology": technology or TECHNOLOGY_BY_SOURCE.get(str(source).strip().lower(), ""),
            "gid": pd.to_numeric(frame[columns["gid"]], errors="coerce"),
            "grid_lat": pd.to_numeric(frame[columns["lat"]], errors="coerce"),
            "grid_lon": pd.to_numeric(frame[columns["lon"]], errors="coerce"),
            "nameplate_mw": pd.to_numeric(frame[columns["nameplate"]], errors="coerce"),
        }
    )
    out = out.dropna(subset=["gid", "grid_lat", "grid_lon", "nameplate_mw"]).copy()
    out["gid"] = out["gid"].astype(int)
    out = out[out["nameplate_mw"] > 0].copy()
    if out.empty:
        raise ValueError(f"No positive-nameplate regridded rows found for source {source!r}.")

    total = float(out["nameplate_mw"].sum())
    if not np.isfinite(total) or total <= 0:
        raise ValueError(f"{source} has non-positive total nameplate capacity.")
    out["normalized_nameplate_weight"] = out["nameplate_mw"] / total
    out["normalized_nameplate_weight_percent"] = out["normalized_nameplate_weight"] * 100.0
    return out.sort_values("gid").reset_index(drop=True)


def load_regridded_weight_tables(
    source_to_csv: Mapping[str, Path | str],
) -> dict[str, pd.DataFrame]:
    """Load normalized regridded nameplate weights for several sources."""

    return {
        str(source).strip().lower(): load_regridded_nameplate_weights(path, source=source)
        for source, path in source_to_csv.items()
    }


def _point_sizes(values: pd.Series, *, min_size: float = 18.0, max_size: float = 260.0) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce").fillna(0.0).clip(lower=0.0)
    if float(numeric.max()) <= 0:
        return pd.Series(min_size, index=values.index)
    scaled = np.sqrt(numeric / float(numeric.max()))
    return min_size + scaled * (max_size - min_size)


def _plot_extent_from_points(frames: list[pd.DataFrame], *, lat_cols: tuple[str, ...], lon_cols: tuple[str, ...]):
    lats: list[pd.Series] = []
    lons: list[pd.Series] = []
    for frame in frames:
        for column in lat_cols:
            if column in frame.columns:
                lats.append(pd.to_numeric(frame[column], errors="coerce"))
        for column in lon_cols:
            if column in frame.columns:
                lons.append(pd.to_numeric(frame[column], errors="coerce"))
    lat = pd.concat(lats).dropna()
    lon = pd.concat(lons).dropna()
    if lat.empty or lon.empty:
        raise ValueError("Cannot determine map extent because no valid lat/lon values were found.")
    minx, maxx = float(lon.min()), float(lon.max())
    miny, maxy = float(lat.min()), float(lat.max())
    width = maxx - minx
    height = maxy - miny
    width = width if width > 0 else 1.0
    height = height if height > 0 else 1.0
    return minx - 0.08 * width, miny - 0.08 * height, maxx + 0.08 * width, maxy + 0.08 * height


def _prepare_state_boundaries(state_shapefile: Path | str, bbox_4326):
    import geopandas as gpd
    from shapely.geometry import box

    states = gpd.read_file(state_shapefile)
    if "STATEFP" in states.columns:
        states = states[
            states["STATEFP"].isin(
                {
                    "01",
                    "04",
                    "05",
                    "06",
                    "08",
                    "09",
                    "10",
                    "11",
                    "12",
                    "13",
                    "16",
                    "17",
                    "18",
                    "19",
                    "20",
                    "21",
                    "22",
                    "23",
                    "24",
                    "25",
                    "26",
                    "27",
                    "28",
                    "29",
                    "30",
                    "31",
                    "32",
                    "33",
                    "34",
                    "35",
                    "36",
                    "37",
                    "38",
                    "39",
                    "40",
                    "41",
                    "42",
                    "44",
                    "45",
                    "46",
                    "47",
                    "48",
                    "49",
                    "50",
                    "51",
                    "53",
                    "54",
                    "55",
                    "56",
                }
            )
        ].copy()
    minx, miny, maxx, maxy = bbox_4326
    width = maxx - minx
    height = maxy - miny
    state_bbox = gpd.GeoDataFrame(
        geometry=[box(minx - 0.08 * width, miny - 0.08 * height, maxx + 0.08 * width, maxy + 0.08 * height)],
        crs="EPSG:4326",
    ).to_crs(states.crs)
    states_focus = gpd.clip(states, state_bbox)
    return states_focus.to_crs(epsg=3857)


def _add_basemap_and_states(ax, states_3857, bounds_3857, *, basemap_zoom: int) -> None:
    import contextily as ctx

    ax.set_xlim(bounds_3857[0], bounds_3857[2])
    ax.set_ylim(bounds_3857[1], bounds_3857[3])
    ctx.add_basemap(ax, source=ctx.providers.Esri.WorldImagery, zoom=basemap_zoom, attribution=False)
    states_3857.boundary.plot(ax=ax, edgecolor="black", linewidth=1.0, zorder=5)
    ax.set_xlim(bounds_3857[0], bounds_3857[2])
    ax.set_ylim(bounds_3857[1], bounds_3857[3])
    ax.set_axis_off()


def plot_regridded_nameplate_weight_map(
    *,
    source_to_csv: Mapping[str, Path | str],
    state_shapefile: Path | str,
    output_path: Path | str,
    ba_code: str = "MISO",
    year: int = 2022,
    basemap_zoom: int = 5,
) -> dict[str, pd.DataFrame]:
    """Plot final regridded points weighted by nameplate contribution."""

    import geopandas as gpd
    import matplotlib.colors as colors
    import matplotlib.pyplot as plt
    from shapely.geometry import box

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tables = load_regridded_weight_tables(source_to_csv)
    bbox_4326 = _plot_extent_from_points(
        list(tables.values()),
        lat_cols=("grid_lat",),
        lon_cols=("grid_lon",),
    )
    bbox = gpd.GeoDataFrame(geometry=[box(*bbox_4326)], crs="EPSG:4326").to_crs(epsg=3857)
    bounds_3857 = bbox.total_bounds
    states_3857 = _prepare_state_boundaries(state_shapefile, bbox_4326)

    source_order = [source for source in ("bchrrr", "nsrdb", "wtk") if source in tables]
    source_order.extend(source for source in tables if source not in source_order)
    fig, axes = plt.subplots(1, len(source_order), figsize=(7.5 * len(source_order), 8), squeeze=False)
    norm = colors.SymLogNorm(
        linthresh=0.001,
        linscale=0.8,
        vmin=0.0,
        vmax=10.0,
        base=10,
        clip=True,
    )

    for col, source in enumerate(source_order):
        table = tables[source].copy()
        technology = str(table["technology"].iloc[0]) if not table.empty else source
        points = gpd.GeoDataFrame(
            table,
            geometry=gpd.points_from_xy(table["grid_lon"], table["grid_lat"]),
            crs="EPSG:4326",
        ).to_crs(epsg=3857)
        ax = axes[0][col]
        points.plot(
            ax=ax,
            column="normalized_nameplate_weight_percent",
            cmap="viridis",
            norm=norm,
            markersize=_point_sizes(table["normalized_nameplate_weight_percent"], min_size=16, max_size=240),
            alpha=0.82,
            edgecolor="white",
            linewidth=0.35,
            zorder=4,
        )
        _add_basemap_and_states(ax, states_3857, bounds_3857, basemap_zoom=basemap_zoom)
        total = float(table["nameplate_mw"].sum())
        ax.set_title(
            f"{technology}\n{len(table):,} grid points; {total:,.1f} MW",
            fontsize=13,
        )

    sm = plt.cm.ScalarMappable(cmap="viridis", norm=norm)
    sm._A = []
    fig.suptitle(
        f"{ba_code} {year} Nameplate Weights for BA Capacity-Factor Aggregation\n"
        "Each regridded weather point contributes by its share of technology nameplate capacity",
        fontsize=17,
        y=0.975,
    )
    fig.subplots_adjust(top=0.82, right=0.88, wspace=0.08)
    colorbar_axis = fig.add_axes([0.90, 0.18, 0.018, 0.58])
    colorbar = fig.colorbar(sm, cax=colorbar_axis)
    colorbar.set_ticks([0, 0.001, 0.01, 0.1, 1, 10])
    colorbar.set_ticklabels(["0", "0.001", "0.01", "0.1", "1", "10"])
    colorbar.set_label("Site CF weight (% of BA technology total, log scale)", fontsize=12)
    fig.savefig(output_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return tables
