"""api.run() 不传 stop_event 时必须靠 SIGTERM 触发优雅退出（README 快速开始的用法）。"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

import python_infra

SRC = str(Path(python_infra.__file__).parent.parent)

SCRIPT = """
import sys
from contextlib import asynccontextmanager
from fastapi import FastAPI
from python_infra import api

marker = sys.argv[2]

@asynccontextmanager
async def lifespan(app):
    yield
    open(marker, "w").write("clean")

api.app.router.lifespan_context = lifespan
api.Cfg.host = "127.0.0.1"
api.Cfg.port = int(sys.argv[1])
api.DefaultRouter.get("/health", lambda: "ok")
api.run()
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until_ready(port: int, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    raise AssertionError("server did not start")


def test_run_without_stop_event_survives_then_shuts_down_on_sigterm(tmp_path):
    port = free_port()
    marker = tmp_path / "shutdown.marker"
    script = tmp_path / "app.py"
    script.write_text(SCRIPT, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": SRC}
    process = subprocess.Popen(
        [sys.executable, str(script), str(port), str(marker)],
        env=env,
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        wait_until_ready(port)
        # 不是“启动即退出”
        time.sleep(0.3)
        assert process.poll() is None
        assert httpx.get(f"http://127.0.0.1:{port}/health", timeout=2).text == '"ok"'

        process.send_signal(signal.SIGTERM)
        process.wait(timeout=10)
        # uvicorn 在优雅关闭后会重新抛回信号，退出码是 -SIGTERM 而不是 0
        assert process.returncode == -signal.SIGTERM, process.stdout.read()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    # lifespan 的关闭阶段确实执行过
    assert marker.read_text() == "clean"
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
