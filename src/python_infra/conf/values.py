"""配置值的类型识别、YAML 解码与环境变量解析。"""

from __future__ import annotations

import os
from dataclasses import fields, is_dataclass
from datetime import timedelta
from typing import Any, Union, get_args, get_origin, get_type_hints

from .duration import parse_duration


def unwrap_optional(typ: Any) -> Any:
    origin = get_origin(typ)
    if origin is Union:
        args = [a for a in get_args(typ) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return typ


def field_types(cls: type) -> dict[str, Any]:
    return {name: unwrap_optional(t) for name, t in get_type_hints(cls).items()}


def coerce(raw: Any, typ: Any) -> Any:
    """把 YAML 值解码成字段类型；与 Go 一样，类型不匹配就报错。"""
    typ = unwrap_optional(typ)
    if raw is None:
        return None
    if typ is timedelta:
        if isinstance(raw, timedelta):
            return raw
        if isinstance(raw, str):
            return parse_duration(raw)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return timedelta(seconds=float(raw))
        raise ValueError(f"cannot decode {raw!r} into duration")
    if typ is bool:
        if isinstance(raw, bool):
            return raw
        raise ValueError(f"cannot decode {raw!r} into bool")
    if typ is str:
        if isinstance(raw, str):
            return raw
        raise ValueError(f"cannot decode {raw!r} into str")
    if typ is int:
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
        raise ValueError(f"cannot decode {raw!r} into int")
    if typ is float:
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return float(raw)
        raise ValueError(f"cannot decode {raw!r} into float")
    origin = get_origin(typ)
    if origin is list:
        (elem,) = get_args(typ) or (Any,)
        if not isinstance(raw, list):
            raise ValueError(f"cannot decode {raw!r} into list")
        if unwrap_optional(elem) is str:
            return [str(item) for item in raw]
        return raw
    return raw


def apply_mapping(instance: Any, data: dict[str, Any]) -> None:
    """把 YAML section 子树写进 dataclass 实例；末声明的 key 忽略，None 保留原值。"""
    types = field_types(type(instance))
    for f in fields(instance):
        if f.name not in data or data[f.name] is None:
            continue
        raw = data[f.name]
        current = getattr(instance, f.name)
        typ = types.get(f.name, Any)
        if is_dataclass(current) and isinstance(raw, dict):
            apply_mapping(current, raw)
            continue
        try:
            setattr(instance, f.name, coerce(raw, typ))
        except ValueError as exc:
            raise ValueError(f"{type(instance).__name__}.{f.name}: {exc}") from exc


def _parse_env(raw: str, typ: Any) -> Any:
    """环境变量字面量解析；失败抛 ValueError，调用方保留原值。"""
    typ = unwrap_optional(typ)
    if typ is str:
        return raw
    if typ is bool:
        lowered = raw.strip().lower()
        if lowered in {"1", "t", "true", "yes", "y", "on"}:
            return True
        if lowered in {"0", "f", "false", "no", "n", "off"}:
            return False
        raise ValueError(f"invalid bool {raw!r}")
    if typ is int:
        return int(raw)
    if typ is float:
        return float(raw)
    if typ is timedelta:
        return parse_duration(raw)
    if get_origin(typ) is list:
        (elem,) = get_args(typ) or (Any,)
        if unwrap_optional(elem) is str:
            return [part.strip() for part in raw.split(",")]
        raise ValueError("unsupported list element type")
    return raw


def env_name(name: str) -> str:
    """section/字段名转环境变量片段：大写，"-" 变 "_"。"""
    return name.replace("-", "_").upper()


def apply_env(instance: Any, prefix: str) -> None:
    """用 SECTION__FIELD 环境变量覆盖实例；解析失败保留文件值。"""
    types = field_types(type(instance))
    for f in fields(instance):
        key = env_name(f.name)
        full = f"{prefix}__{key}" if prefix else key
        current = getattr(instance, f.name)
        if is_dataclass(current):
            apply_env(current, full)
            continue
        raw = os.environ.get(full)
        if raw is None:
            continue
        try:
            setattr(instance, f.name, _parse_env(raw, types.get(f.name, Any)))
        except ValueError:
            continue
