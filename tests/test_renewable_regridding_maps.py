from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_renewable_regridding_maps():
    path = ROOT / "paper_data" / "notebooks" / "renewable_regridding_maps.py"
    spec = importlib.util.spec_from_file_location("renewable_regridding_maps", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_regridded_nameplate_weights_sum_to_one_for_2022_power_curve_inputs():
    maps = load_renewable_regridding_maps()
    regridded_dir = ROOT / "paper_data" / "data" / "source_inputs" / "eia860_2022_regridded_points"

    for source in ("bchrrr", "nsrdb"):
        weights = maps.load_regridded_nameplate_weights(regridded_dir / f"MISO_{source}.csv", source=source)

        assert not weights.empty
        assert weights["gid"].is_unique
        assert weights["nameplate_mw"].gt(0).all()
        assert weights["normalized_nameplate_weight"].between(0, 1).all()
        assert weights["normalized_nameplate_weight"].sum() == pytest.approx(1.0)


def test_source_column_inference_handles_supported_prefixes():
    pd = pytest.importorskip("pandas")
    maps = load_renewable_regridding_maps()

    for source in ("bchrrr", "wtk", "nsrdb"):
        frame = pd.DataFrame(
            {
                f"{source}_gid": [1],
                f"{source}_nameplate": [10.0],
                f"{source}_lat": [41.0],
                f"{source}_lon": [-101.0],
            }
        )

        assert maps.source_columns(frame, source) == {
            "gid": f"{source}_gid",
            "nameplate": f"{source}_nameplate",
            "lat": f"{source}_lat",
            "lon": f"{source}_lon",
        }


def test_missing_required_columns_raise_clear_errors():
    pd = pytest.importorskip("pandas")
    maps = load_renewable_regridding_maps()

    with pytest.raises(ValueError, match="Could not find lat column"):
        maps.source_columns(
            pd.DataFrame({"bchrrr_gid": [1], "bchrrr_nameplate": [10.0], "bchrrr_lon": [-101.0]}),
            "bchrrr",
        )
