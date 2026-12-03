"""HTTP 服务：FastAPI app、默认路由组与 /api 组、MCP 挂载、优雅关闭。"""

from __future__ import annotations

import socket
import threading
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import APIRouter, FastAPI
from starlette.routing import Route

from .. import logger
from .conf import Cfg
from .router import ROUTES, Router, RouteSpec


def _lifespan():
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # 挂载的 Starlette 子应用 lifespan 不会自动运行，这里统一启动 MCP session manager。
        from .. import mcp

        async with mcp.lifespan():
            yield

    return lifespan


app = FastAPI(title="python-infra", lifespan=_lifespan())
DefaultRouter = Router(app)
ApiRouter = DefaultRouter.group("/api")


def mount_mcp(pattern: str, server: Any) -> None:
    """把 MCP server 的 Streamable HTTP 端点注册到精确路径（与 Go 版 /mcp 一致，不做斜杠重定向）。"""
    from mcp.server.transport_security import TransportSecuritySettings

    sub = server.streamable_http_app(
        streamable_http_path="/",
        json_response=False,
        stateless_http=False,
        # Go 版没有 DNS rebinding 防护；显式关闭，避免 TestClient 或反向代理被拒。
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    endpoint = sub.routes[0].endpoint
    app.router.routes.append(Route(pattern, endpoint=endpoint, methods=None))
    ROUTES.record(RouteSpec(path=pattern, methods=None, endpoint=endpoint, mounted=True))


def run(stop_event: threading.Event | None = None) -> None:
    """监听 Cfg.host:port，收到关闭信号后优雅退出（阻塞调用）。"""
    if not Cfg.host or not Cfg.port:
        raise RuntimeError("api.run: nil config")
    _check_port(Cfg.host, Cfg.port)
    _print_routes()

    config = uvicorn.Config(
        app,
        host=Cfg.host,
        port=Cfg.port,
        log_config=None,
        access_log=False,
        timeout_keep_alive=max(1, int(Cfg.readHeaderTimeout.total_seconds())),
        # 关闭 host 头校验：Go 版同样不校验；反向代理和容器场景下 Host 经常不是监听地址。
        forwarded_allow_ips="*",
    )
    server = uvicorn.Server(config)

    if stop_event is not None:
        def shutdown_watcher() -> None:
            stop_event.wait()
            server.should_exit = True

        threading.Thread(target=shutdown_watcher, daemon=True).start()
    # stop_event 为 None 时交给 uvicorn 自己的 SIGINT/SIGTERM 处理。
    try:
        server.run()
    finally:
        if server.started:
            logger.L("module", "api").info("api server stopped")


def _check_port(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError as exc:
            raise RuntimeError(f"apiserver.run: listen {host}:{port}: {exc}") from exc


def _print_routes() -> None:
    log = logger.L("module", "api")
    for spec in ROUTES.sorted_specs():
        log.info("api route", pattern=spec.describe())


__all__ = ["APIRouter", "ApiRouter", "DefaultRouter", "app", "mount_mcp", "run"]
