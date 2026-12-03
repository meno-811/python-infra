"""MCP 配置段：与 Go 版 mcp 段一致。"""

from __future__ import annotations

from dataclasses import dataclass, field

from python_infra import conf


@dataclass
class Config:
    name: str = field(default="MCP-Server", metadata={"desc": "MCP 服务名称；分组式时名字不太重要"})
    desc: str = field(default="", metadata={"desc": "MCP 服务描述"})
    version: str = field(default="v0.0.1", metadata={"desc": "MCP 服务版本"})
    transport: str = field(default="httpstream", metadata={"desc": "传输方式：stdio 或 httpstream；当前只支持 httpstream"})
    httpstreamroute: str = field(default="/mcp", metadata={"desc": "Streamable HTTP 路由；不在 /api 下"})


cfg = Config()
conf.mount("mcp", cfg, description="MCP 的配置项目")
