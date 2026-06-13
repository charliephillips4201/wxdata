from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_population_weighting_maps():
    path = ROOT / "paper_data" / "notebooks" / "population_weighting_maps.py"
    spec = importlib.util.spec_from_file_location("population_weighting_maps", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_clean_county_fips_preserves_leading_zeroes_and_decimal_inputs():
    maps = load_population_weighting_maps()

    assert maps.clean_county_fips("27001.0") == "27001"
    assert maps.clean_county_fips("1001") == "01001"
    assert maps.clean_county_fips("00123") == "00123"
    assert maps.clean_county_fips("") == ""


def test_arthur_block_population_centroid_matches_notebook_example():
    maps = load_population_weighting_maps()
    example_dir = (
        ROOT
        / "paper_data"
        / "data"
        / "source_inputs"
        / "county_weather_provenance"
        / "arthur_county_point_selection_example"
    )

    blocks, centroid = maps.load_arthur_block_population_centroid(
        example_dir / "arthur_county_block_population_2020.csv",
        example_dir / "arthur_county_tiger_block_points_2020.csv",
    )

    assert len(blocks) == 46
    assert int(blocks["POP100"].sum()) == 434
    assert int((blocks["POP100"] > 0).sum()) == 28
    assert centroid.loc[0, "county_fips"] == "31005"
    assert centroid.loc[0, "population"] == 434
    assert centroid.loc[0, "county_pop_lat"] == pytest.approx(41.5699464218894)
    assert centroid.loc[0, "county_pop_lon"] == pytest.approx(-101.67917201428571)


def test_miso_ba_county_population_weights_sum_to_one_for_total_and_subregion():
    maps = load_population_weighting_maps()
    provenance_dir = ROOT / "paper_data" / "data" / "source_inputs" / "county_weather_provenance"

    for ba_code in ("MISO", "MISO_0001"):
        weights = maps.load_ba_county_population_weights(
            provenance_dir / "ba_service_territory_2019.csv",
            provenance_dir / "county_populations_2000_to_2020.csv",
            ba_code,
        )

        assert not weights.empty
        assert weights["county_fips"].str.len().eq(5).all()
        assert weights["pop_2020"].gt(0).all()
        assert weights["normalized_ba_weather_weight"].between(0, 1).all()
        assert weights["normalized_ba_weather_weight"].sum() == pytest.approx(1.0)


def test_total_miso_context_comes_from_ba_service_territory_counties():
    maps = load_population_weighting_maps()
    provenance_dir = ROOT / "paper_data" / "data" / "source_inputs" / "county_weather_provenance"

    weights = maps.load_miso_county_population_weights(
        provenance_dir / "ba_service_territory_2019.csv",
        provenance_dir / "county_populations_2000_to_2020.csv",
    )

    assert len(weights) == 922
    assert not weights["county_fips"].str.startswith("30").any()
    assert weights["normalized_ba_weather_weight"].sum() == pytest.approx(1.0)
