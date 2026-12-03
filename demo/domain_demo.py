"""demo/domain-demo：配置、日志、HTTP、MCP、调度器和优雅退出的完整编排。

在仓库根目录运行：
    PYTHONPATH=src .venv/bin/python -m demo.domain_demo
首次运行会生成 config.yaml 并退出；填好后再运行。
"""

from __future__ import annotations

import signal
import threading
from dataclasses import dataclass, field

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from python_infra import api, conf, logger, mcp, orm, scheduler


@dataclass
class AppConfig:
    app_id: str = field(default="", metadata={"desc": "应用 ID"})


app_config = AppConfig()


class User(orm.Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))


@dataclass
class EchoIn:
    text: str = field(default="", metadata={"desc": "要回显的文本"})


@dataclass
class EchoOut:
    text: str = field(default="", metadata={"desc": "回显的文本"})


def echo(_: EchoIn) -> EchoOut:
    return EchoOut(text=_.text)


def list_users() -> dict:
    return {"users": []}


def health() -> str:
    return "ok\n"


def register() -> None:
    conf.mount("app", app_config, description="应用配置")
    orm.mount(User)
    scheduler.mount("heartbeat", "@every 30s", lambda: logger.L("module", "heartbeat").info("heartbeat"))
    api.ApiRouter.group("demo").get("/users", list_users)
    api.DefaultRouter.get("/health", health)
    mcp.McpRouter.add_tools(mcp.new_tool("echo", "原样返回 text", echo))


def main() -> None:
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    register()
    conf.load("./config.yaml")
    logger.init(logger.Cfg.level)
    orm.init()
    mcp.init()

    worker = threading.Thread(target=scheduler.run, args=(stop,), daemon=True)
    worker.start()
    try:
        api.run(stop_event=stop)
    finally:
        stop.set()
        worker.join()
        orm.close()


if __name__ == "__main__":
    main()
