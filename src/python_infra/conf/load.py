"""配置加载的唯一入口：模板生成 -> YAML 解码 -> 环境变量覆盖。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .template import generate_sections_template
from .values import apply_env, apply_mapping


class ConfigCreatedError(RuntimeError):
    """首次运行时配置文件由模板生成；填好后重跑即可。"""


@dataclass
class Section:
    value: Any
    description: str = ""


_sections: dict[str, Section] = {}


def mount(section: str, value: Any, *, description: str | None = None) -> None:
    """把业务包自持的 dataclass 实例注册到 YAML 顶层 section；必须在 load 前调用。"""
    if not section:
        raise ValueError("conf.mount: empty section name")
    _sections[section] = Section(value=value, description=description or "")


def load(path: str) -> None:
    """读取 YAML、解码已挂载 section、应用环境变量覆盖。

    文件不存在时按已挂载 section 生成模板并抛 ConfigCreatedError（与 Go 版一致，
    首次运行先填配置再重跑）。任何一步失败都不做部分加载。
    """
    p = Path(path)
    if not p.exists():
        template = generate_sections_template(_sections)
        p.write_text(template, encoding="utf-8")
        raise ConfigCreatedError(f"config {path} created from template, fill it and rerun")

    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"parse config {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(f"parse config {path}: top level must be a mapping")

    for name, entry in _sections.items():
        node = data.get(name)
        if node is None:
            continue
        if not isinstance(node, dict):
            raise ValueError(f"section {name}: must be a mapping")
        try:
            apply_mapping(entry.value, node)
        except ValueError as exc:
            raise ValueError(f"section {name}: {exc}") from exc

    for name, entry in _sections.items():
        apply_env(entry.value, name.replace("-", "_").upper())
