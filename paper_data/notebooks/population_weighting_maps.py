"""Population-weighting map helpers for the county weather notebooks."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def _import_contextily():
    """Import contextily without relying on the Windows certificate store."""

    import ssl

    import certifi
    from geopy.geocoders import options as geopy_options

    if geopy_options.default_ssl_context is None:
        geopy_options.default_ssl_context = ssl.create_default_context(cafile=certifi.where())

    import contextily as ctx

    return ctx


def clean_county_fips(value: object) -> str:
    """Return a 5-character county FIPS string from CSV values like 27001.0."""

    if pd.isna(value):
        return ""
    text = str(value).strip()
    if not text:
        return ""
    text = text.split(".", maxsplit=1)[0]
    digits = "".join(ch for ch in text if ch.isdigit())
    return digits.zfill(5) if digits else ""


def load_ba_county_population_weights(
    ba_mapping_csv: Path | str,
    county_population_csv: Path | str,
    ba_code: str,
    *,
    population_column: str = "pop_2020",
) -> pd.DataFrame:
    """Load county population weights used to aggregate county weather to a BA."""

    ba_code = str(ba_code).strip().upper()
    ba_mapping = pd.read_csv(ba_mapping_csv, dtype=str)
    county_population = pd.read_csv(county_population_csv, dtype=str)

    if "County_FIPS" not in ba_mapping.columns:
        raise ValueError(f"{ba_mapping_csv} is missing County_FIPS.")
    if "BA_Code" not in ba_mapping.columns:
        raise ValueError(f"{ba_mapping_csv} is missing BA_Code.")
    if "county_FIPS" not in county_population.columns:
        raise ValueError(f"{county_population_csv} is missing county_FIPS.")
    if population_column not in county_population.columns:
        raise ValueError(f"{county_population_csv} is missing {population_column}.")

    ba_mapping = ba_mapping.copy()
    ba_mapping["BA_Code"] = ba_mapping["BA_Code"].astype(str).str.strip().str.upper()
    ba_mapping["county_fips"] = ba_mapping["County_FIPS"].map(clean_county_fips)

    county_population = county_population.copy()
    county_population["county_fips"] = county_population["county_FIPS"].map(clean_county_fips)
    county_population[population_column] = pd.to_numeric(
        county_population[population_column],
        errors="coerce",
    )

    ba_counties = ba_mapping[ba_mapping["BA_Code"].eq(ba_code)].copy()
    if ba_counties.empty:
        raise ValueError(f"No counties found for BA_Code={ba_code!r}.")

    keep_population = ["county_fips", population_column]
    for column in ("state_name", "county_name"):
        if column in county_population.columns:
            keep_population.append(column)

    merged = ba_counties.merge(
        county_population.loc[:, keep_population],
        on="county_fips",
        how="left",
        validate="many_to_one",
    )
    if merged[population_column].isna().any():
        missing = ", ".join(sorted(merged.loc[merged[population_column].isna(), "county_fips"].unique()))
        raise ValueError(f"Missing {population_column} for county_fips: {missing}")

    total_population = float(merged[population_column].sum())
    if not np.isfinite(total_population) or total_population <= 0:
        raise ValueError(f"{ba_code} has non-positive total {population_column}.")

    merged["normalized_ba_weather_weight"] = merged[population_column] / total_population
    return merged.sort_values("county_fips").reset_index(drop=True)


def load_miso_county_population_weights(
    ba_mapping_csv: Path | str,
    county_population_csv: Path | str,
    *,
    population_column: str = "pop_2020",
) -> pd.DataFrame:
    """Load total MISO county population rows for map context."""

    return load_ba_county_population_weights(
        ba_mapping_csv,
        county_population_csv,
        "MISO",
        population_column=population_column,
    )


def load_arthur_block_population_centroid(
    block_population_csv: Path | str,
    tiger_points_csv: Path | str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load Arthur County block points and compute population-weighted centroid."""

    block_population = pd.read_csv(block_population_csv, dtype={"GEOID20": str})
    tiger_points = pd.read_csv(tiger_points_csv, dtype={"GEOID20": str})

    required_population = {"GEOID20", "POP100"}
    required_points = {"GEOID20", "INTPTLAT", "INTPTLON"}
    missing_population = required_population.difference(block_population.columns)
    missing_points = required_points.difference(tiger_points.columns)
    if missing_population:
        raise ValueError(f"{block_population_csv} is missing: {', '.join(sorted(missing_population))}")
    if missing_points:
        raise ValueError(f"{tiger_points_csv} is missing: {', '.join(sorted(missing_points))}")

    blocks = block_population.merge(tiger_points, on="GEOID20", how="inner", validate="one_to_one")
    blocks["POP100"] = pd.to_numeric(blocks["POP100"], errors="coerce")
    blocks["INTPTLAT"] = pd.to_numeric(blocks["INTPTLAT"], errors="coerce")
    blocks["INTPTLON"] = pd.to_numeric(blocks["INTPTLON"], errors="coerce")
    blocks["county_fips"] = blocks["GEOID20"].str[:5]
    blocks = blocks.dropna(subset=["POP100", "INTPTLAT", "INTPTLON"]).copy()

    if blocks.empty:
        raise ValueError("No block rows remain after merging population and TIGER point inputs.")

    total_population = float(blocks["POP100"].sum())
    if not np.isfinite(total_population) or total_population <= 0:
        raise ValueError("Arthur County block population sum must be positive.")

    blocks["normalized_block_population_weight"] = blocks["POP100"] / total_population
    blocks["POP100_times_INTPTLAT"] = blocks["POP100"] * blocks["INTPTLAT"]
    blocks["POP100_times_INTPTLON"] = blocks["POP100"] * blocks["INTPTLON"]

    centroid = blocks.groupby("county_fips", as_index=False).agg(
        population=("POP100", "sum"),
        sum_population_times_lat=("POP100_times_INTPTLAT", "sum"),
        sum_population_times_lon=("POP100_times_INTPTLON", "sum"),
    )
    centroid["county_pop_lat"] = centroid["sum_population_times_lat"] / centroid["population"]
    centroid["county_pop_lon"] = centroid["sum_population_times_lon"] / centroid["population"]
    return blocks.reset_index(drop=True), centroid


def load_arthur_block_population_polygons(
    block_population_csv: Path | str,
    block_geometry_file: Path | str,
    *,
    block_geometry_layer: str | None = "Block20",
    county_fips: str = "31005",
):
    """Load Arthur County Census block polygons and attach POP100 values."""

    import geopandas as gpd

    block_population = pd.read_csv(block_population_csv, dtype={"GEOID20": str})
    if "GEOID20" not in block_population.columns or "POP100" not in block_population.columns:
        raise ValueError(f"{block_population_csv} must include GEOID20 and POP100.")
    block_population = block_population[["GEOID20", "POP100"]].copy()
    block_population["POP100"] = pd.to_numeric(block_population["POP100"], errors="coerce")

    read_kwargs = {}
    if block_geometry_layer:
        read_kwargs["layer"] = block_geometry_layer
    sample = gpd.read_file(block_geometry_file, rows=1, **read_kwargs)
    geoid_column = next(
        (column for column in ("GEOID20", "GEOID") if column in sample.columns),
        None,
    )
    if not geoid_column:
        raise ValueError(f"{block_geometry_file} must include GEOID20 or GEOID.")

    where = f"{geoid_column} LIKE '{county_fips}%'"
    block_polygons = gpd.read_file(block_geometry_file, where=where, **read_kwargs)
    if block_polygons.empty:
        raise ValueError(f"No block polygons found for county FIPS {county_fips}.")
    if geoid_column != "GEOID20":
        block_polygons = block_polygons.rename(columns={geoid_column: "GEOID20"})

    block_polygons["GEOID20"] = block_polygons["GEOID20"].astype(str)
    merged = block_polygons.merge(block_population, on="GEOID20", how="inner", validate="one_to_one")
    if len(merged) != len(block_population):
        raise ValueError(
            f"Expected {len(block_population)} Arthur block polygons, found {len(merged)} after merging."
        )
    return merged


def plot_ba_county_population_map(
    *,
    ba_code: str,
    ba_mapping_csv: Path | str,
    county_population_csv: Path | str,
    county_shapefile: Path | str,
    state_shapefile: Path | str,
    output_path: Path | str,
    population_column: str = "pop_2020",
    basemap_zoom: int = 5,
) -> pd.DataFrame:
    """Plot county population weights for one BA and save the figure."""

    import geopandas as gpd
    import matplotlib.colors as colors
    import matplotlib.pyplot as plt
    from shapely.geometry import box

    ctx = _import_contextily()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ba_code = str(ba_code).strip().upper()
    weights = load_ba_county_population_weights(
        ba_mapping_csv,
        county_population_csv,
        ba_code,
        population_column=population_column,
    )
    miso_weights = load_miso_county_population_weights(
        ba_mapping_csv,
        county_population_csv,
        population_column=population_column,
    )

    counties = gpd.read_file(county_shapefile)
    states = gpd.read_file(state_shapefile)
    if "GEOID" not in counties.columns:
        raise ValueError(f"{county_shapefile} must include a GEOID column.")
    if "STATEFP" not in counties.columns or "STATEFP" not in states.columns:
        raise ValueError("County and state shapefiles must include STATEFP.")

    contiguous_state_fips = {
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
    counties = counties[counties["STATEFP"].isin(contiguous_state_fips)].copy()
    states = states[states["STATEFP"].isin(contiguous_state_fips)].copy()

    target_crs = counties.crs
    counties = counties.to_crs(target_crs)
    states = states.to_crs(target_crs)

    miso_counties = counties.merge(
        miso_weights[["county_fips"]],
        left_on="GEOID",
        right_on="county_fips",
        how="inner",
    )
    if miso_counties.empty:
        raise ValueError("No total MISO counties were found in the county shapefile.")

    minx, miny, maxx, maxy = miso_counties.total_bounds
    width = maxx - minx
    height = maxy - miny
    bbox = gpd.GeoDataFrame(
        geometry=[
            box(
                minx - 0.04 * width,
                miny - 0.03 * height,
                maxx + 0.04 * width,
                maxy + 0.03 * height,
            )
        ],
        crs=target_crs,
    )
    state_bbox = gpd.GeoDataFrame(
        geometry=[
            box(
                minx - 0.10 * width,
                miny - 0.09 * height,
                maxx + 0.10 * width,
                maxy + 0.09 * height,
            )
        ],
        crs=target_crs,
    )

    selected = counties.merge(
        weights[["county_fips", population_column, "normalized_ba_weather_weight"]],
        left_on="GEOID",
        right_on="county_fips",
        how="inner",
    )
    selected = gpd.clip(selected, bbox)
    unselected = miso_counties[~miso_counties["GEOID"].isin(selected["GEOID"])].copy()
    unselected = gpd.clip(unselected, bbox)
    states_focus = gpd.clip(states, state_bbox)

    for frame in (bbox, selected, unselected, states_focus):
        frame.to_crs(epsg=3857, inplace=True)
    plot_bounds = bbox.total_bounds
    selected_area = gpd.GeoDataFrame(geometry=[selected.geometry.unary_union], crs=selected.crs)

    fig, ax = plt.subplots(figsize=(15, 10))
    if not unselected.empty:
        unselected.plot(ax=ax, color="#d9d9d9", edgecolor="white", linewidth=0.35, alpha=0.72)

    positive_population = selected[selected[population_column] > 0].copy()
    if positive_population.empty:
        raise ValueError(f"{ba_code} has no positive {population_column} counties to plot.")

    weight_column = "normalized_ba_weather_weight_percent"
    positive_population[weight_column] = positive_population["normalized_ba_weather_weight"] * 100.0
    cmap = "viridis"
    norm = colors.SymLogNorm(
        linthresh=0.001,
        linscale=0.8,
        vmin=0.0,
        vmax=10.0,
        base=10,
        clip=True,
    )
    positive_population.plot(
        ax=ax,
        column=weight_column,
        cmap=cmap,
        norm=norm,
        edgecolor="white",
        linewidth=0.35,
        alpha=0.9,
    )

    ax.set_xlim(plot_bounds[0], plot_bounds[2])
    ax.set_ylim(plot_bounds[1], plot_bounds[3])
    ctx.add_basemap(ax, source=ctx.providers.Esri.WorldImagery, zoom=basemap_zoom, attribution=False)
    states_focus.boundary.plot(ax=ax, edgecolor="black", linewidth=1.05, zorder=6)
    selected_area.boundary.plot(ax=ax, edgecolor="#c1121f", linewidth=1.25, zorder=7)
    ax.set_xlim(plot_bounds[0], plot_bounds[2])
    ax.set_ylim(plot_bounds[1], plot_bounds[3])

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm._A = []
    colorbar = fig.colorbar(sm, ax=ax, shrink=0.92, pad=0.01)
    colorbar.set_ticks([0, 0.001, 0.01, 0.1, 1, 10])
    colorbar.set_ticklabels(["0", "0.001", "0.01", "0.1", "1", "10"])
    colorbar.set_label("County weather weight (% of BA total, log scale)", fontsize=12)

    population_total = int(weights[population_column].sum())
    ax.set_title(
        f"{ba_code} County Population Weights for BA Weather Aggregation\n"
        f"{len(weights):,} counties; total 2020 population {population_total:,}; weights sum to 1.0",
        fontsize=16,
    )
    ax.set_axis_off()
    plt.tight_layout()
    fig.savefig(output_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return weights


def plot_arthur_block_population_centroid_map(
    *,
    block_population_csv: Path | str,
    tiger_points_csv: Path | str,
    county_shapefile: Path | str,
    block_geometry_file: Path | str,
    output_path: Path | str,
    block_geometry_layer: str | None = "Block20",
    basemap_zoom: int = 10,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Plot Arthur County block polygons and the weighted centroid."""

    import geopandas as gpd
    import matplotlib.colors as colors
    import matplotlib.pyplot as plt
    from shapely.geometry import box

    ctx = _import_contextily()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    blocks, centroid = load_arthur_block_population_centroid(block_population_csv, tiger_points_csv)
    county_fips = centroid.loc[0, "county_fips"]
    block_polygons = load_arthur_block_population_polygons(
        block_population_csv,
        block_geometry_file,
        block_geometry_layer=block_geometry_layer,
        county_fips=county_fips,
    )

    counties = gpd.read_file(county_shapefile)
    if "GEOID" not in counties.columns:
        raise ValueError(f"{county_shapefile} must include a GEOID column.")
    county = counties[counties["GEOID"].eq(county_fips)].copy()
    if county.empty:
        raise ValueError(f"{county_shapefile} does not include county GEOID={county_fips}.")

    block_polygons = block_polygons.to_crs(county.crs)
    centroid_point = gpd.GeoDataFrame(
        centroid,
        geometry=gpd.points_from_xy(centroid["county_pop_lon"], centroid["county_pop_lat"]),
        crs="EPSG:4326",
    ).to_crs(county.crs)

    minx, miny, maxx, maxy = county.total_bounds
    width = maxx - minx
    height = maxy - miny
    bbox = gpd.GeoDataFrame(
        geometry=[box(minx - 0.05 * width, miny - 0.05 * height, maxx + 0.05 * width, maxy + 0.05 * height)],
        crs=county.crs,
    )
    county_focus = gpd.clip(county, bbox)

    block_polygons = gpd.clip(block_polygons, bbox)

    for frame in (bbox, county_focus, block_polygons, centroid_point):
        frame.to_crs(epsg=3857, inplace=True)

    fig, ax = plt.subplots(figsize=(12, 10))
    county_focus.boundary.plot(ax=ax, edgecolor="#c1121f", linewidth=2.0)

    norm = colors.Normalize(vmin=0, vmax=float(block_polygons["POP100"].max()))
    block_polygons.plot(
        ax=ax,
        column="POP100",
        cmap="viridis",
        norm=norm,
        edgecolor="white",
        linewidth=0.45,
        alpha=0.76,
    )

    centroid_point.plot(
        ax=ax,
        marker="*",
        color="#00f5d4",
        edgecolor="black",
        linewidth=0.8,
        markersize=420,
        label="Population-weighted centroid",
        zorder=5,
    )

    ctx.add_basemap(ax, source=ctx.providers.Esri.WorldImagery, zoom=basemap_zoom, attribution=False)
    county_focus.boundary.plot(ax=ax, edgecolor="#c1121f", linewidth=2.0)

    sm = plt.cm.ScalarMappable(cmap="viridis", norm=norm)
    sm._A = []
    colorbar = fig.colorbar(sm, ax=ax, shrink=0.85, pad=0.01)
    colorbar.set_label("Census block population, 2020", fontsize=12)

    population = int(centroid.loc[0, "population"])
    lat = float(centroid.loc[0, "county_pop_lat"])
    lon = float(centroid.loc[0, "county_pop_lon"])
    ax.set_title(
        "Arthur County, NE Population-Weighted Weather Point\n"
        f"{len(blocks)} blocks; 2020 population {population:,}; centroid ({lat:.6f}, {lon:.6f})",
        fontsize=16,
    )
    ax.legend(loc="lower left", frameon=True, framealpha=0.85)
    ax.set_axis_off()
    plt.tight_layout()
    fig.savefig(output_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return blocks, centroid
