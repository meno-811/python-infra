"""logger：级别过滤、字段绑定（Go 风格成对参数）、输出格式。"""

from __future__ import annotations

import io
import logging

from python_infra import logger


def _capture(level: str) -> tuple[io.StringIO, logging.Logger]:
    logger.init(level)
    base = logging.getLogger("python_infra")
    stream = io.StringIO()
    for handler in base.handlers:
        handler.stream = stream
    return stream, base


def test_level_filtering():
    stream, _ = _capture("warn")
    logger.L().info("hidden")
    logger.L().warn("shown")
    text = stream.getvalue()
    assert "hidden" not in text
    assert "shown" in text


def test_bind_pairs_and_kwargs():
    stream, _ = _capture("debug")
    log = logger.L("module", "api", request_id="42")
    log.info("hello", user=7)
    text = stream.getvalue()
    assert "module=api" in text
    assert "request_id=42" in text
    assert "user=7" in text
    assert 'msg=hello' in text


def test_values_with_spaces_are_quoted():
    stream, _ = _capture("info")
    logger.L().info("start", note="a b=c")
    assert 'note="a b=c"' in stream.getvalue()


def test_from_logging_wraps_stdlib():
    base = logging.getLogger("python_infra_test_custom")
    base.propagate = False
    base.setLevel(logging.DEBUG)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    base.addHandler(handler)
    logger.from_logging(base).info("direct")
    assert "direct" in stream.getvalue()
