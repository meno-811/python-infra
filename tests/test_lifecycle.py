"""端到端：按 Go 版启动顺序跑一遍 demo，验证 HTTP、MCP、调度器、优雅退出。"""

from __future__ import annotations

import socket
import threading
import time
from dataclasses import dataclass
from datetime import timedelta

import httpx
import pytest
from sqlalchemy.orm import Mapped, mapped_column

from python_infra import api, conf, logger, mcp, orm, scheduler
from test_conf import _sections


@dataclass
class AppConfig:
    app_id: str = ""


class User(orm.Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)


@dataclass
class EchoIn:
    text: str = ""


@dataclass
class EchoOut:
    text: str = ""


def echo(inp: EchoIn) -> EchoOut:
    return EchoOut(text=inp.text)


def health():
    return "ok\n"


def users():
    return {"users": []}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until_ready(port: int, path: str = "/health", timeout: float = 5.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}{path}", timeout=0.2).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    raise AssertionError("server did not start")


@pytest.fixture
def live(tmp_path):
    _sections.clear()
    logger.init("error")
    mcp.McpRouter = mcp.Router()
    api.ROUTES.reset()
    # 重建 app：前一个测试可能注册过路由
    from fastapi import FastAPI

    api.app.router.routes[:] = []
    api.DefaultRouter = api.Router(api.app)
    api.ApiRouter = api.DefaultRouter.group("/api")
    api.Cfg.host = "127.0.0.1"
    api.Cfg.port = free_port()
    api.Cfg.shutdownTimeout = __import__("datetime").timedelta(seconds=3)
    yield tmp_path
    _sections.clear()


def test_full_lifecycle(live, tmp_path, monkeypatch):
    import python_infra.mcp.conf as mcp_conf

    monkeypatch.setattr(mcp_conf.cfg, "httpstreamroute", "/mcp")

    # 1. 注册阶段：配置 / 模型 / 任务 / 路由 / MCP 工具
    conf.mount("app", AppConfig())

    orm.Cfg.sqlite.filepath = str(tmp_path)
    orm._reset_for_tests()
    orm.mount(User)

    ticks: list[float] = []
    scheduler._jobs.clear()
    scheduler._frozen = False
    scheduler.mount("tick", "@every 50ms", lambda: ticks.append(time.time()))

    api.DefaultRouter.get("/health", health)
    api.ApiRouter.group("demo").get("/users", users)
    mcp.McpRouter.add_tools(mcp.new_tool("echo", "原样返回", echo))

    # 2. 启动阶段：conf.load -> logger.Init -> orm.Init -> mcp.Init
    (tmp_path / "config.yaml").write_text(
        f"apiserver:\n  host: 127.0.0.1\n  port: {api.Cfg.port}\napp:\n  app_id: demo\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    conf.load("config.yaml")
    assert conf._sections["app"].value.app_id == "demo"
    orm.init()
    mcp.init()

    stop = threading.Event()
    scheduler_thread = threading.Thread(target=scheduler.run, args=(stop,), daemon=True)
    scheduler_thread.start()
    api_thread = threading.Thread(target=api.run, args=(stop,), daemon=True)
    api_thread.start()

    try:
        wait_until_ready(api.Cfg.port)
        client = httpx.Client(base_url=f"http://127.0.0.1:{api.Cfg.port}", timeout=5)
        # 3. HTTP 服务可用
        assert client.get("/health").json() == "ok\n"
        assert client.get("/api/demo/users").json() == {"users": []}
        # 4. MCP 与 HTTP 同端口
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        response = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "e2e", "version": "1"},
                },
            },
            headers=headers,
        )
        assert response.status_code == 200
        assert "protocolVersion" in response.text
        client.close()
    finally:
        # 5. 优雅退出：先停服务，再关数据库
        stop.set()
        api_thread.join(timeout=10)
        scheduler_thread.join(timeout=10)
        orm.close()

    assert not api_thread.is_alive()
    assert not scheduler_thread.is_alive()
    assert ticks  # 调度器确实执行过任务
    # 端口已经释放
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", api.Cfg.port), timeout=0.2).close()
