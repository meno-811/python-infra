"""HTTP 服务的配置段：与 Go 版 apiserver 段字段一致。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from python_infra import conf


@dataclass
class Config:
    host: str = field(default="0.0.0.0", metadata={"desc": "HTTP 监听地址"})
    port: int = field(default=8080, metadata={"desc": "HTTP 监听端口；业务路由、MCP、健康检查共用一个端口"})
    readHeaderTimeout: timedelta = field(
        default=timedelta(seconds=5), metadata={"desc": "HTTP 读取请求头超时"}
    )
    shutdownTimeout: timedelta = field(
        default=timedelta(seconds=5), metadata={"desc": "HTTP 优雅关闭超时"}
    )


Cfg = Config()
conf.mount("apiserver", Cfg, description="HTTP 服务的配置项目")
