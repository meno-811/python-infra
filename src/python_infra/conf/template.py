"""按 dataclass 生成可填写的 YAML 模板（首运行 conf.load 时写盘）。"""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from datetime import timedelta
from typing import Any, get_origin

from .duration import format_duration
from .values import field_types, unwrap_optional

_UNSAFE_WORDS = {"true", "false", "yes", "no", "on", "off", "null", "y", "n", "~"}


def _is_safe_plain(text: str) -> bool:
    if not text or text.lower() in _UNSAFE_WORDS:
        return False
    if text[0].isdigit():
        return False
    return all(ch.isalnum() or ch in "_-./" for ch in text)


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, timedelta):
        return format_duration(value)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value if _is_safe_plain(value) else json.dumps(value)
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        items = ", ".join(_scalar(item) for item in value)
        return f"[{items}]"
    return "null"


def _write_description(out: list[str], indent: int, desc: str | None) -> None:
    if not desc:
        return
    for line in desc.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n"):
        out.append(" " * indent + "# " + line)


def _render_instance(instance: Any, indent: int) -> list[str]:
    out: list[str] = []
    prefixes = " " * indent
    types = field_types(type(instance))
    for f in fields(instance):
        _write_description(out, indent, f.metadata.get("desc"))
        value = getattr(instance, f.name)
        typ = types.get(f.name, Any)
        if is_dataclass(value):
            out.append(f"{prefixes}{f.name}:")
            out.extend(_render_instance(value, indent + 2))
        elif unwrap_optional(typ) is timedelta:
            out.append(f"{prefixes}{f.name}: {_scalar(value)}")
        elif get_origin(unwrap_optional(typ)) is list:
            out.append(f"{prefixes}{f.name}: {_scalar(list(value))}")
        else:
            out.append(f"{prefixes}{f.name}: {_scalar(value)}")
    return out


def generate_sections_template(sections: dict[str, Any]) -> str:
    """为已挂载的 section 生成 YAML；按 section 名排序保证输出稳定。"""
    out: list[str] = []
    for name in sorted(sections):
        entry = sections[name]
        _write_description(out, 0, entry.description)
        out.append(f"{name}:")
        out.extend(_render_instance(entry.value, 2))
    return "\n".join(out) + "\n"
