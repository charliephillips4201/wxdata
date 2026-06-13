"""Shared stateless HSDS helpers."""

from __future__ import annotations

import os
import random
import time
from typing import Any

import numpy as np
import pandas as pd

from wxdata.config import WxDataConfig
from wxdata.secrets import resolve_api_key, resolve_local_settings


DEFAULT_HSDS_ENDPOINT = "https://developer.nlr.gov/api/hsds"
DEFAULT_PRIVATE_HSDS_ENDPOINT = "http://localhost:5101"
DEFAULT_HSDS_RETRIES = 8
DEFAULT_HSDS_RETRY_BASE_SECONDS = 15.0
DEFAULT_HSDS_RETRY_MAX_SECONDS = 180.0


def hsds_kwargs(
    config: WxDataConfig,
    *,
    api_key: str | None = None,
    profile_override: str | None = None,
    endpoint_override: str | None = None,
) -> dict[str, str]:
    """Build rex HSDS keyword arguments from config and environment."""

    settings = config.settings.get("weather", {})
    weather_settings = settings if isinstance(settings, dict) else {}
    local_hsds = resolve_local_settings(config, "hsds")
    raw_profile = str(
        profile_override
        or weather_settings.get("hsds_profile")
        or local_hsds.get("profile")
        or "public"
    ).lower()
    profile = "private" if raw_profile == "local" else raw_profile
    profile_settings = local_hsds.get(profile)
    profile_settings = profile_settings if isinstance(profile_settings, dict) else {}
    endpoint = str(
        endpoint_override
        or weather_settings.get("hsds_endpoint")
        or profile_settings.get("endpoint")
        or (DEFAULT_HSDS_ENDPOINT if profile == "public" else DEFAULT_PRIVATE_HSDS_ENDPOINT)
    )
    resolved_key = resolve_api_key(config, "hsds", explicit=api_key, env_var="HSDS_API_KEY")
    kwargs: dict[str, str] = {"endpoint": endpoint}
    if profile == "public" or "developer.nlr.gov" in endpoint:
        if not resolved_key:
            raise RuntimeError(
                "HSDS API key is not set. Add it to ignored configs/local.yaml as "
                "api_keys.hsds, or set HSDS_API_KEY."
            )
        kwargs["api_key"] = resolved_key
    else:
        private_key = api_key or os.getenv("HSDS_API_KEY") or profile_settings.get("api_key")
        if private_key:
            kwargs["api_key"] = str(private_key)
    username = os.getenv("HSDS_USERNAME") or profile_settings.get("username")
    password = os.getenv("HSDS_PASSWORD") or profile_settings.get("password")
    bucket = os.getenv("HSDS_BUCKET") or profile_settings.get("bucket") or local_hsds.get("bucket")
    if username:
        kwargs["username"] = str(username)
    if password:
        kwargs["password"] = str(password)
    if bucket:
        kwargs["bucket"] = str(bucket)
    return kwargs


def _chunk_size(config: WxDataConfig) -> int:
    settings = config.settings.get("weather", {})
    if isinstance(settings, dict) and settings.get("gid_chunk_size"):
        return int(settings["gid_chunk_size"])
    return 800


def _retry_settings(config: WxDataConfig) -> tuple[int, float, float]:
    settings = config.settings.get("weather", {})
    if not isinstance(settings, dict):
        return (
            DEFAULT_HSDS_RETRIES,
            DEFAULT_HSDS_RETRY_BASE_SECONDS,
            DEFAULT_HSDS_RETRY_MAX_SECONDS,
        )
    return (
        int(settings.get("retry_count", DEFAULT_HSDS_RETRIES)),
        float(settings.get("retry_base_seconds", DEFAULT_HSDS_RETRY_BASE_SECONDS)),
        float(settings.get("retry_max_seconds", DEFAULT_HSDS_RETRY_MAX_SECONDS)),
    )


def _iter_exception_messages(exc: Exception):
    current: BaseException | None = exc
    while current is not None:
        yield str(current)
        current = current.__cause__ or current.__context__


def _should_retry(exc: Exception) -> bool:
    retry_tokens = (
        "429",
        "502",
        "503",
        "504",
        "timeout",
        "timed out",
        "too many 503",
        "too many requests",
        "service unavailable",
        "temporarily unavailable",
        "max retry",
        "maxretries",
        "retryerror",
        "connectionerror",
        "connection reset",
        "connection aborted",
        "remote disconnected",
        "readtimeout",
        "connecttimeout",
        "eof occurred",
        "server limits",
        "oserror/ioerror from h5pyd",
    )
    for msg in _iter_exception_messages(exc):
        low = msg.lower()
        if any(token in low for token in retry_tokens):
            return True
    return False


def _retry_call(config: WxDataConfig, label: str, fn, on_retry=None):
    retry_count, base_sleep, max_sleep = _retry_settings(config)
    for attempt in range(1, retry_count + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt >= retry_count or not _should_retry(exc):
                raise
            sleep_s = min(base_sleep * (2 ** (attempt - 1)), max_sleep)
            sleep_s *= random.uniform(0.7, 1.3)
            print(f"  HSDS retry {attempt}/{retry_count} for {label}: {exc}", flush=True)
            if on_retry is not None:
                try:
                    on_retry(attempt, exc)
                except Exception as reopen_exc:
                    print(f"  Retry hook failed for {label}: {reopen_exc}", flush=True)
            print(f"  Sleeping {sleep_s:.1f}s before retry...", flush=True)
            time.sleep(sleep_s)
    raise RuntimeError(f"Retry loop ended unexpectedly for {label}.")


def _open_resource(res_path: str, hsds_options: dict[str, str]):
    import rex

    return rex.Resource(res_path, hsds=True, hsds_kwargs=hsds_options)


def _reopen_handler(handler_ref: dict[str, object], label: str) -> None:
    try:
        handler_ref["handler"].close()
    except Exception:
        pass
    handler_ref["handler"] = _open_resource(
        str(handler_ref["res_path"]),
        handler_ref["hsds_options"],  # type: ignore[arg-type]
    )
    print(f"  Reopened HSDS Resource for {label}", flush=True)


def _read_array_with_retry(
    config: WxDataConfig,
    handler_ref: dict[str, object],
    key: str,
    gids: np.ndarray,
    label: str,
    *,
    time_selection: slice | None = None,
) -> np.ndarray:
    selection = time_selection if time_selection is not None else slice(None)

    def do_read():
        return handler_ref["handler"][key, selection, gids]

    def on_retry(_attempt: int, _exc: Exception):
        _reopen_handler(handler_ref, str(handler_ref.get("name", "handler")))

    return _retry_call(config, f"dataset:{label}", do_read, on_retry=on_retry)


def _time_index_and_selection_for_source(source: str, index: Any) -> tuple[pd.DatetimeIndex, slice | None]:
    """Return hourly output timestamps and the HSDS time selector for one source."""

    dt_index = pd.DatetimeIndex(pd.to_datetime(index, utc=True))
    positions = np.flatnonzero(dt_index.minute == 0)
    if len(positions) == 0:
        raise ValueError(f"{source} time index has no top-of-hour timestamps.")
    if len(positions) == 1:
        return dt_index[positions], slice(int(positions[0]), int(positions[0]) + 1, 1)

    step = int(positions[1] - positions[0])
    expected = np.arange(int(positions[0]), int(positions[-1]) + 1, step)
    if not np.array_equal(positions, expected):
        raise ValueError(
            f"{source} top-of-hour timestamps are not regularly spaced, so wxdata cannot "
            "read them as a safe HSDS slice. Inspect the resource time_index before downloading."
        )
    return dt_index[positions], slice(int(positions[0]), int(positions[-1]) + 1, step)


def _time_strings(index: Any) -> list[str]:
    dt_index = pd.DatetimeIndex(pd.to_datetime(index, utc=True))
    return dt_index.strftime("%Y-%m-%dT%H:%M:%SZ").tolist()


def _resolve_key(
    config: WxDataConfig,
    handler_ref: dict[str, object],
    candidates: tuple[str, ...],
    gids: np.ndarray,
    *,
    time_selection: slice | None = None,
) -> str:
    """Find the first dataset name that exists in a resource file."""

    for key in candidates:
        try:
            _read_array_with_retry(
                config,
                handler_ref,
                key,
                gids[:1],
                f"resolve:{key}",
                time_selection=time_selection,
            )
            return key
        except Exception:
            continue
    raise ValueError(f"No valid resource dataset found. Tried: {', '.join(candidates)}")

