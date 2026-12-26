"""配置加载：随包发布的默认契约/SLA 字典 + 用户覆盖路径。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

_PACKAGE_DATA = Path(__file__).parent / "data"


def default_contracts_path() -> Path:
    return _PACKAGE_DATA / "contracts.yaml"


def default_sla_path() -> Path:
    return _PACKAGE_DATA / "sla_policies.yaml"


def load_yaml(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"配置文件格式应为映射结构：{p}")
    return data


def load_contracts(path: str | Path | None = None) -> dict[str, Any]:
    return load_yaml(path or default_contracts_path())


def load_sla(path: str | Path | None = None) -> dict[str, Any]:
    return load_yaml(path or default_sla_path())


DEFAULT_PROFILE = "workday-9-18"


def resolve_profile(sla_config: dict[str, Any],
                    profile_name: str | None = None) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    """解析指定日历 profile，返回 (profile 名, calendar 配置, policies, priority_map)。

    顶层 calendar/policies 始终作为默认 profile（workday-9-18），保持旧配置兼容；
    profiles.<name> 下的同名块用于其他服务口径（如 service-7x12）。
    """
    name = profile_name or sla_config.get("default_profile") or DEFAULT_PROFILE
    if name == DEFAULT_PROFILE:
        return (
            name,
            sla_config.get("calendar", {}),
            sla_config.get("policies", {}),
            {},
        )
    profile = (sla_config.get("profiles") or {}).get(name)
    if not isinstance(profile, dict):
        available = [DEFAULT_PROFILE, *(sla_config.get("profiles") or {}).keys()]
        raise ValueError(f"未找到日历 profile '{name}'，可用：{', '.join(available)}")
    return (
        name,
        profile.get("calendar", {}),
        profile.get("policies", {}),
        profile.get("priority_map", {}) or {},
    )
