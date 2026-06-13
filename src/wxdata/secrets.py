"""Local secret loading for API keys.

Secrets are intentionally read from ignored local files or environment
variables, not from tracked run configs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from wxdata.config import WxDataConfig


LOCAL_SECRET_FILES = (
    ".wxdata.local.yaml",
    ".wxdata.local.yml",
    ".wxdata.local.json",
    "configs/local.yaml",
    "configs/local.yml",
    "configs/local.json",
)


def _load_mapping(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
    else:
        try:
            import yaml  # type: ignore
        except ImportError as exc:  # pragma: no cover - PyYAML is in environment.yml
            raise RuntimeError(f"PyYAML is required to read local secret file {path}.") from exc
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise RuntimeError(f"Could not parse local secret file {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Local secret file must contain a mapping: {path}")
    return data


def _candidate_secret_paths(config: WxDataConfig) -> list[Path]:
    settings = config.settings.get("secrets", {})
    configured_paths: list[Path] = []
    if isinstance(settings, dict):
        raw_path = settings.get("local_path")
        if raw_path:
            path = Path(str(raw_path))
            configured_paths.append(path if path.is_absolute() else Path.cwd() / path)

    roots = [Path.cwd(), *Path.cwd().parents]
    candidates: list[Path] = configured_paths
    for root in roots:
        for name in LOCAL_SECRET_FILES:
            candidates.append(root / name)

    seen: set[Path] = set()
    unique: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def _lookup_secret(data: dict[str, Any], key_name: str, env_var: str | None) -> str | None:
    aliases = [
        key_name,
        key_name.lower(),
        key_name.upper(),
        f"{key_name}_api_key",
        f"{key_name.upper()}_API_KEY",
    ]
    if env_var:
        aliases.append(env_var)

    groups = [data]
    api_keys = data.get("api_keys")
    if isinstance(api_keys, dict):
        groups.insert(0, api_keys)
    if key_name.lower() == "hsds":
        hsds = data.get("hsds")
        if isinstance(hsds, dict):
            profile = str(hsds.get("profile", "public")).lower()
            profile_settings = hsds.get(profile)
            if isinstance(profile_settings, dict):
                groups.insert(0, profile_settings)
            groups.insert(0, hsds)

    for group in groups:
        for alias in aliases:
            value = group.get(alias)
            if value:
                return str(value)
    return None


def resolve_local_settings(config: WxDataConfig, group_name: str) -> dict[str, Any]:
    """Return one local-only settings group from ignored config files."""

    for path in _candidate_secret_paths(config):
        if not path.exists():
            continue
        data = _load_mapping(path)
        group = data.get(group_name)
        if isinstance(group, dict):
            return group
    return {}


def resolve_api_key(
    config: WxDataConfig,
    key_name: str,
    *,
    explicit: str | None = None,
    env_var: str | None = None,
) -> str | None:
    """Resolve an API key from explicit value, environment, or ignored local file."""

    if explicit:
        return explicit
    if env_var and os.getenv(env_var):
        return os.environ[env_var]
    for path in _candidate_secret_paths(config):
        if not path.exists():
            continue
        value = _lookup_secret(_load_mapping(path), key_name, env_var)
        if value:
            return value
    return None
