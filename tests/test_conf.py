"""conf：模板生成、YAML 解码、默认值、环境变量覆盖、持续时间解析。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from python_infra import conf
from python_infra.conf import _sections


@dataclass
class Nested:
    size: int = 5
    tags: list[str] = field(default_factory=lambda: ["a", "b"])


@dataclass
class Biz:
    app_id: str = ""
    page_size: int = 20
    ratio: float = 0.5
    enabled: bool = False
    ttl: timedelta = timedelta(seconds=5)
    nested: Nested = field(default_factory=Nested)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    _sections.clear()
    monkeypatch.chdir(tmp_path)
    yield tmp_path
    _sections.clear()


def test_first_run_writes_template_and_raises(isolated):
    biz = Biz()
    conf.mount("feishu", biz, description="飞书应用配置")
    with pytest.raises(conf.ConfigCreatedError):
        conf.load("config.yaml")
    text = (isolated / "config.yaml").read_text(encoding="utf-8")
    assert "# 飞书应用配置" in text
    assert "feishu:" in text
    assert "page_size: 20" in text
    assert "ttl: 5s" in text
    assert "tags: [a, b]" in text


def test_load_decodes_and_applies_defaults(isolated):
    biz = Biz()
    conf.mount("feishu", biz)
    (isolated / "config.yaml").write_text(
        "feishu:\n  app_id: abc\n  page_size: 30\n  nested:\n    size: 9\n", encoding="utf-8"
    )
    conf.load("config.yaml")
    assert biz.app_id == "abc"
    assert biz.page_size == 30
    assert biz.nested.size == 9
    assert biz.nested.tags == ["a", "b"]  # 文件缺失的字段保留默认


def test_env_overrides_file_and_parses_types(isolated, monkeypatch):
    biz = Biz()
    conf.mount("feishu", biz)
    (isolated / "config.yaml").write_text("feishu:\n  app_id: abc\n", encoding="utf-8")
    monkeypatch.setenv("FEISHU__APP_ID", "from-env")
    monkeypatch.setenv("FEISHU__ENABLED", "true")
    monkeypatch.setenv("FEISHU__TTL", "1h30m")
    monkeypatch.setenv("FEISHU__NESTED__SIZE", "42")
    conf.load("config.yaml")
    assert biz.app_id == "from-env"
    assert biz.enabled is True
    assert biz.ttl == timedelta(seconds=5400)
    assert biz.nested.size == 42


def test_invalid_env_keeps_file_value(isolated, monkeypatch):
    biz = Biz()
    conf.mount("feishu", biz)
    (isolated / "config.yaml").write_text("feishu:\n  page_size: 30\n", encoding="utf-8")
    monkeypatch.setenv("FEISHU__PAGE_SIZE", "not-an-int")
    conf.load("config.yaml")
    assert biz.page_size == 30


def test_missing_section_leaves_defaults(isolated):
    biz = Biz()
    conf.mount("feishu", biz)
    (isolated / "config.yaml").write_text("other: {}\n", encoding="utf-8")
    conf.load("config.yaml")
    assert biz == Biz()


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("5s", 5), ("500ms", 0.5), ("1h30m", 5400), ("1m", 60), ("0", 0), ("1.5s", 1.5)],
)
def test_parse_duration(text, seconds):
    assert conf.parse_duration(text).total_seconds() == seconds


def test_parse_duration_rejects_garbage():
    with pytest.raises(ValueError):
        conf.parse_duration("5 seconds")
    with pytest.raises(ValueError):
        conf.parse_duration("s")
