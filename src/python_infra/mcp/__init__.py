"""MCP 适配层：业务只写普通函数，server、schema 和路由由本包生成。"""

from __future__ import annotations

import inspect
import threading
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, fields, is_dataclass
from typing import Annotated, Any, Callable, get_type_hints

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field, TypeAdapter

from .. import logger
from .conf import cfg

LIST_GROUPS_TOOL = "list-groups"


@dataclass
class Tool:
    name: str
    description: str
    fn: Callable[..., Any]
    in_type: type
    out_type: type


@dataclass
class GroupInfo:
    name: str
    desc: str
    path: str


def _is_struct(typ: Any) -> bool:
    return isinstance(typ, type) and (issubclass(typ, BaseModel) or is_dataclass(typ))


def _field_specs(typ: type) -> list[tuple[str, Any, Any, str | None]]:
    """返回 (name, annotation, default, description)；default 为 ... 表示必填。"""
    specs = []
    if issubclass(typ, BaseModel):
        for name, info in typ.model_fields.items():
            default = ... if info.is_required() else info.default
            specs.append((name, info.annotation, default, info.description))
        return specs
    hints = get_type_hints(typ)
    for f in fields(typ):
        required = f.default is inspect.Parameter.empty and f.default_factory is inspect.Parameter.empty
        default = ... if required else f.default
        specs.append((f.name, hints[f.name], default, f.metadata.get("desc")))
    return specs


def _build_wrapper(tool: Tool) -> Callable[..., Any]:
    """把 (in_struct) -> out_struct 包装成 MCP 能识别的、参数展开到根对象的函数。"""
    adapter = TypeAdapter(tool.in_type)

    def make_args(kwargs: dict[str, Any]) -> Any:
        if issubclass(tool.in_type, BaseModel):
            return tool.in_type.model_validate(kwargs)
        return adapter.validate_python(kwargs)

    if inspect.iscoroutinefunction(tool.fn):

        async def wrapper(**kwargs: Any) -> Any:
            return await tool.fn(make_args(kwargs))

    else:

        def wrapper(**kwargs: Any) -> Any:  # type: ignore[misc]
            return tool.fn(make_args(kwargs))

    params = []
    for name, annotation, default, description in _field_specs(tool.in_type):
        if description:
            annotation = Annotated[annotation, Field(description=description)]
        params.append(
            inspect.Parameter(
                name,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if default is ... else default,
                annotation=annotation,
            )
        )
    wrapper.__signature__ = inspect.Signature(params, return_annotation=tool.out_type)  # type: ignore[attr-defined]
    wrapper.__name__ = tool.name
    wrapper.__doc__ = tool.description
    return wrapper


class Router:
    """工具/分组树；每个节点在 init 时变成独立的 MCP server。"""

    def __init__(self, name: str = "", desc: str = "", version: str = ""):
        self.name = name
        self.desc = desc
        self.version = version
        self.tools: dict[str, Tool] = {}
        self.groups: dict[str, Router] = {}
        self._lock = threading.RLock()
        self._frozen = False

    def group(self, name: str, desc: str = "", version: str = "") -> "Router":
        with self._lock:
            if self._frozen:
                raise RuntimeError(f"router {self.name} is frozen, cannot add group {name}")
            if name in self.groups:
                raise RuntimeError(f"group {name} already exists")
            child = Router(name, desc, version)
            self.groups[name] = child
            return child

    def add_tools(self, *tools: Tool) -> None:
        with self._lock:
            if self._frozen:
                raise RuntimeError(f"router {self.name} is frozen, cannot add tools")
            for tool in tools:
                if tool.name in self.tools:
                    raise RuntimeError(f"tool {tool.name} already exists")
                self.tools[tool.name] = tool

    def children(self, route: str) -> list[GroupInfo]:
        return [
            GroupInfo(name=name, desc=self.groups[name].desc, path=route.rstrip("/") + "/" + name)
            for name in sorted(self.groups)
        ]


McpRouter = Router()


def new_tool(name: str, description: str, fn: Callable[..., Any]) -> Tool:
    """把业务函数包成工具注册载体；In/Out 必须是 dataclass 或 pydantic BaseModel。"""
    signature = inspect.signature(fn, eval_str=True)
    params = list(signature.parameters.values())
    if len(params) != 1:
        raise TypeError(f"tool {name}: must take exactly one input parameter, got {len(params)}")
    in_type = params[0].annotation
    out_type = signature.return_annotation
    if not _is_struct(in_type):
        raise TypeError(f"tool {name}: In must be a dataclass or BaseModel, got {in_type!r}")
    if not _is_struct(out_type):
        raise TypeError(f"tool {name}: Out must be a dataclass or BaseModel, got {out_type!r}")
    return Tool(name=name, description=description, fn=fn, in_type=in_type, out_type=out_type)


@dataclass
class _ListGroupsIn:
    pass


@dataclass
class _ListGroupsOut:
    groups: list[GroupInfo]


def _new_server(router: Router, route: str) -> MCPServer:
    server = MCPServer(name=router.name or "MCP-Server", description=router.desc, version=router.version)
    router._frozen = True
    if LIST_GROUPS_TOOL in router.tools:
        raise RuntimeError(f"tool name {LIST_GROUPS_TOOL!r} is reserved for group discovery")
    tools = dict(router.tools)
    groups = router.children(route)
    if groups:
        tool = Tool(
            name=LIST_GROUPS_TOOL,
            description="列出当前 MCP server 的直接子组；各组是独立的 MCP server，用同一 host:port 连接其 path",
            fn=lambda _: _ListGroupsOut(groups=groups),
            in_type=_ListGroupsIn,
            out_type=_ListGroupsOut,
        )
        tools[LIST_GROUPS_TOOL] = tool
    for name in sorted(tools):
        tool = tools[name]
        server.add_tool(
            _build_wrapper(tool),
            name=tool.name,
            description=tool.description,
            structured_output=True,
        )
    return server


def _build(router: Router, route: str, out: list[tuple[str, MCPServer]]) -> None:
    out.append((route, _new_server(router, route)))
    for name in sorted(router.groups):
        _build(router.groups[name], route.rstrip("/") + "/" + name, out)


_servers: list[MCPServer] = []


def init() -> None:
    """按 mcp 配置建 server 并注册到 api 路由；必须在 api.run 前、工具注册后调用。"""
    log = logger.L("module", "mcp")
    if cfg.transport == "stdio":
        log.error("stdio MCP 尚未实现")
        raise NotImplementedError("stdio MCP is not implemented")
    McpRouter.name = cfg.name
    McpRouter.desc = cfg.desc
    McpRouter.version = cfg.version

    from .. import api

    nodes: list[tuple[str, MCPServer]] = []
    _build(McpRouter, cfg.httpstreamroute, nodes)
    for route, server in nodes:
        api.mount_mcp(route, server)
        log.info("mcp server registered", name=route, route=route)
    _servers.clear()
    _servers.extend(server for _, server in nodes)


@asynccontextmanager
async def lifespan():
    """统一启动所有 MCP server 的 session manager（挂载的子应用 lifespan 不会自动运行）。"""
    async with AsyncExitStack() as stack:
        for server in _servers:
            await stack.enter_async_context(server.session_manager.run())
        yield
