"""Go 风格持续时间（5s、500ms、1h30m）的解析与格式化。"""

from __future__ import annotations

import re
from datetime import timedelta

_UNIT_SECONDS = {
    "ns": 1e-9,
    "us": 1e-6,
    "µs": 1e-6,
    "ms": 1e-3,
    "s": 1.0,
    "m": 60.0,
    "h": 3600.0,
}

_PART = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h)")


def parse_duration(text: str) -> timedelta:
    """解析 Go 风格持续时间，如 "5s"、"500ms"、"1h30m"；非法输入抛 ValueError。"""
    if text == "0":
        return timedelta(0)
    pos = 0
    seconds = 0.0
    for match in _PART.finditer(text):
        if match.start() != pos:
            raise ValueError(f"invalid duration {text!r}")
        seconds += float(match.group(1)) * _UNIT_SECONDS[match.group(2)]
        pos = match.end()
    if pos != len(text) or pos == 0:
        raise ValueError(f"invalid duration {text!r}")
    return timedelta(seconds=seconds)


def format_duration(value: timedelta) -> str:
    """把 timedelta 写成模板里可读的 Go 风格字符串。"""
    total = value.total_seconds()
    if total == 0:
        return "0s"
    if total >= 1 and total.is_integer():
        return f"{int(total)}s"
    if total >= 1:
        return f"{total:g}s"
    return f"{round(total * 1000, 3):g}ms"
