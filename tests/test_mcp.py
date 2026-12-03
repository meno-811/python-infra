"""mcp：工具 schema 生成、分组树、list-groups、保留名、冻结。"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient

import python_infra.api as api
import python_infra.mcp as m
from python_infra import logger
from python_infra.mcp.conf import cfg


@dataclass
class EchoIn:
    text: str = field(default="", metadata={"desc": "要回显的文本"})


@dataclass
class EchoOut:
    text: str = field(default="", metadata={"desc": "回显的文本"})


def echo(inp: EchoIn) -> EchoOut:
    return EchoOut(text=inp.text)


HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}


@pytest.fixture
def mcp_env(monkeypatch):
    logger.init("error")
    m.McpRouter = m.Router()
    cfg.name, cfg.desc, cfg.version, cfg.httpstreamroute = "Test", "", "v1", "/mcp"
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.routing import Route

    def mount(pattern, server):
        sub = server.streamable_http_app(
            streamable_http_path="/",
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        api.app.router.routes.append(Route(pattern, endpoint=sub.routes[0].endpoint, methods=None))

    monkeypatch.setattr(api, "mount_mcp", mount)
    yield
    m._servers.clear()
    api.app.router.routes[:] = [r for r in api.app.router.routes if not getattr(r, "path", "").startswith("/mcp")]


def rpc(client, path, session, id_, method, params=None):
    body = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params:
        body["params"] = params
    response = client.post(path, json=body, headers={**HEADERS, "mcp-session-id": session})
    text = response.text
    for line in text.splitlines():
        if line.startswith("data: "):
            import json

            return json.loads(line[len("data: "):])
    return {}


def open_session(client, path="/mcp"):
    response = client.post(path, json=INIT, headers=HEADERS)
    assert response.status_code == 200
    return response.headers["mcp-session-id"]


def test_new_tool_rejects_scalar_types():
    def bad(inp: str) -> EchoOut:  # noqa: ANN001
        return EchoOut()

    with pytest.raises(TypeError, match="In must be"):
        m.new_tool("bad", "desc", bad)


def test_tool_requires_single_input_param():
    with pytest.raises(TypeError, match="exactly one"):
        m.new_tool("bad", "desc", echo if False else (lambda: EchoOut()))  # noqa: E731


def test_duplicate_and_reserved_names(mcp_env):
    root = m.McpRouter
    root.add_tools(m.new_tool("echo", "d", echo))
    with pytest.raises(RuntimeError, match="already exists"):
        root.add_tools(m.new_tool("echo", "d", echo))
    root.add_tools(m.new_tool("list-groups", "d", echo))
    with pytest.raises(RuntimeError, match="reserved"):
        m.init()


def test_schema_generation_and_call(mcp_env):
    m.McpRouter.add_tools(m.new_tool("echo", "原样返回 text", echo))
    m.init()
    with TestClient(api.app) as client:
        session = open_session(client)
        listing = rpc(client, "/mcp", session, 2, "tools/list")
        tool = listing["result"]["tools"][0]
        assert tool["name"] == "echo"
        assert tool["inputSchema"]["properties"]["text"]["description"] == "要回显的文本"
        result = rpc(client, "/mcp", session, 3, "tools/call", {"name": "echo", "arguments": {"text": "hi"}})
        assert result["result"]["structuredContent"] == {"text": "hi"}


def test_group_tree_and_list_groups(mcp_env):
    root = m.McpRouter
    root.add_tools(m.new_tool("echo", "root", echo))
    group = root.group("g", "分组", "v1")
    group.add_tools(m.new_tool("echo", "group", echo))
    root.group("n", "空组", "v1")
    m.init()

    with TestClient(api.app) as client:
        session = open_session(client, "/mcp")
        names = {t["name"] for t in rpc(client, "/mcp", session, 2, "tools/list")["result"]["tools"]}
        assert names == {"echo", "list-groups"}
        groups = rpc(client, "/mcp", session, 3, "tools/call", {"name": "list-groups", "arguments": {}})
        paths = {g["path"] for g in groups["result"]["structuredContent"]["groups"]}
        assert paths == {"/mcp/g", "/mcp/n"}

        group_session = open_session(client, "/mcp/g")
        result = rpc(client, "/mcp/g/", group_session, 2, "tools/call", {"name": "echo", "arguments": {"text": "x"}})
        assert result["result"]["structuredContent"] == {"text": "x"}


def test_frozen_after_init(mcp_env):
    m.init()
    with pytest.raises(RuntimeError, match="frozen"):
        m.McpRouter.add_tools(m.new_tool("late", "d", echo))


def test_stdio_not_implemented(mcp_env):
    cfg.transport = "stdio"
    try:
        with pytest.raises(NotImplementedError):
            m.init()
    finally:
        cfg.transport = "httpstream"
