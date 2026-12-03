from __future__ import annotations

from dataclasses import dataclass, field

from python_infra import conf


@dataclass
class Config:
    level: str = field(
        default="info",
        metadata={"desc": "日志级别；可选 debug、info、warn、error，默认 info"},
    )


Cfg = Config()
conf.mount("logger", Cfg, description="日志的配置项目")
