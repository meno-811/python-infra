from __future__ import annotations

import json
import logging
import sys
from typing import Any

_LOGGER_NAME = "python_infra"


def _quote(value: Any) -> str:
    if isinstance(value, str) and (not value or any(ch.isspace() or ch == "=" for ch in value)):
        return json.dumps(value)
    return str(value)


class _Formatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        parts = [
            f"time={self.formatTime(record, '%Y-%m-%dT%H:%M:%S%z')}",
            f"level={record.levelname}",
            f"msg={_quote(record.getMessage())}",
        ]
        for key, value in getattr(record, "fields", {}).items():
            parts.append(f"{key}={_quote(value)}")
        if record.exc_info and record.exc_info[1] is not None:
            parts.append(f"error={_quote(str(record.exc_info[1]))}")
        return " ".join(parts)


class Logger:
    """业务依赖的日志接口：四个级别 + bind。"""

    def __init__(self, base: logging.Logger, fields: dict[str, Any] | None = None):
        self._base = base
        self._fields = dict(fields or {})

    def _log(self, level: int, msg: str, **kwargs: Any) -> None:
        fields = {**self._fields, **kwargs}
        self._base.log(level, msg, extra={"fields": fields} if fields else None)

    def debug(self, msg: str, **kwargs: Any) -> None:
        self._log(logging.DEBUG, msg, **kwargs)

    def info(self, msg: str, **kwargs: Any) -> None:
        self._log(logging.INFO, msg, **kwargs)

    def warn(self, msg: str, **kwargs: Any) -> None:
        self._log(logging.WARNING, msg, **kwargs)

    warning = warn

    def error(self, msg: str, **kwargs: Any) -> None:
        self._log(logging.ERROR, msg, **kwargs)

    def exception(self, msg: str, **kwargs: Any) -> None:
        fields = {**self._fields, **kwargs}
        self._base.exception(msg, extra={"fields": fields} if fields else None)

    def bind(self, *args: Any, **kwargs: Any) -> "Logger":
        """返回带固定字段的子日志器；支持 Go 风格成对参数 bind("module", "api")。"""
        fields = dict(self._fields)
        fields.update(_pairs(args))
        fields.update(kwargs)
        return Logger(self._base, fields)


def _pairs(args: tuple[Any, ...]) -> dict[str, Any]:
    if len(args) % 2 != 0:
        raise ValueError("logger fields must be key/value pairs")
    return {str(args[i]): args[i + 1] for i in range(0, len(args), 2)}


def _level(name: str) -> int:
    return {
        "debug": logging.DEBUG,
        "info": logging.INFO,
        "warn": logging.WARNING,
        "error": logging.ERROR,
    }.get(name.lower(), logging.INFO)


def init(level: str) -> None:
    """按配置初始化全局日志；重复调用会替换 handler，不叠加。"""
    base = logging.getLogger(_LOGGER_NAME)
    base.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_Formatter())
    base.addHandler(handler)
    base.setLevel(_level(level))
    base.propagate = False


_default_logger: Logger = Logger(logging.getLogger(_LOGGER_NAME))


def L(*args: Any, **kwargs: Any) -> Logger:
    """当前全局日志器；带参数时返回附加字段的子日志器：L("module", "api")。"""
    if not args and not kwargs:
        return _default_logger
    return _default_logger.bind(*args, **kwargs)


def from_logging(base: logging.Logger) -> Logger:
    """包装已有 stdlib logger，用于自定义 handler 或测试。"""
    return Logger(base)


# 先初始化一次默认级别，main 里 conf.load 之后再按 logger.Cfg.level 调 init。
init("info")

from .conf import Cfg  # noqa: E402  (import 时完成 conf.mount)
