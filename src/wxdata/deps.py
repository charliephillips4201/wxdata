"""Optional dependency checks for the full wxdata stack."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import warnings


REQUIRED_RUNTIME_MODULES = (
    "tell",
    "reV",
    "rex",
    "pandas",
    "numpy",
    "h5py",
    "h5pyd",
    "geopandas",
    "requests",
    "matplotlib",
    "pkg_resources",
)


def dependency_status() -> dict[str, bool]:
    """Return whether each runtime dependency can be imported."""

    os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "wxdata-matplotlib"))
    status: dict[str, bool] = {}
    for name in REQUIRED_RUNTIME_MODULES:
        try:
            spec = importlib.util.find_spec(name)
            if spec is None:
                status[name] = False
                continue
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", category=UserWarning)
                __import__(name)
            status[name] = True
        except Exception:
            status[name] = False
    return status
