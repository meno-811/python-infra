"""路由注册：业务只依赖这里的方法，底层是 FastAPI/Starlette。

业务路由用 FastAPI 的 APIRouter 挂载；组级中间件沿用 Go 版的语义：
中间件是 `(app) -> app` 的包装函数（或 Starlette 的 Middleware 描述），
`use` 对当前组和之后创建的子组生效，传给单个注册方法的只对本次生效。
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

from fastapi import APIRouter
from fastapi.routing import APIRoute
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import BaseRoute

MiddlewareFactory = Callable[[Any], Any]


class RouteSpec:
    def __init__(self, path: str, methods: list[str] | None, endpoint: Any, mounted: bool = False):
        self.path = path
        self.methods = methods
        self.endpoint = endpoint
        self.mounted = mounted

    def describe(self) -> str:
        if self.mounted:
            return self.path
        methods = ",".join(self.methods or [])
        return f"{methods} {self.path}" if methods else self.path


class _RouteRegistry:
    """启动清单 + 重复注册检测：run 之前注册的所有路由，启动时打印一次。"""

    specs: list[RouteSpec] = []
    _seen: set[tuple[str, str]] = set()

    def record(self, spec: RouteSpec) -> None:
        keys = [(m, spec.path) for m in (spec.methods or ["*"])]
        for key in keys:
            if key in self._seen:
                raise RuntimeError(f"route already registered: {key[0]} {key[1]}")
            self._seen.add(key)
        self.specs.append(spec)

    def sorted_specs(self) -> list[RouteSpec]:
        return sorted(self.specs, key=lambda s: s.describe())

    def reset(self) -> None:
        self.specs.clear()
        self._seen.clear()


ROUTES = _RouteRegistry()


def _wrap(app: Any, middleware: Any) -> Any:
    if isinstance(middleware, Middleware):
        return middleware.cls(app, *middleware.args, **middleware.kwargs)
    return middleware(app)


class _AsgiHolder:
    """包一层，让 Starlette 把 endpoint 当 ASGI 应用而不是“函数=GET 路由”。"""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self.app(scope, receive, send)


class Router:
    """薄路由组：继承前缀与中间件，路由最终落到同一个 FastAPI app 的 router 上。"""

    def __init__(self, app: Any, prefix: str = "", middlewares: Sequence[Any] = ()):
        self._app = app
        self.prefix = prefix
        self._middlewares = list(middlewares)

    def _full(self, pattern: str) -> str:
        return join_prefix(self.prefix, pattern)

    def _register(
        self,
        methods: list[str] | None,
        pattern: str,
        endpoint: Callable[..., Any],
        middlewares: Sequence[Any] = (),
        name: str | None = None,
        **kwargs: Any,
    ) -> None:
        path = self._full(pattern)
        route = APIRoute(
            path,
            endpoint,
            methods=methods,
            name=name or f"{endpoint.__module__}.{endpoint.__qualname__}",
            **kwargs,
        )
        for middleware in reversed([*self._middlewares, *middlewares]):
            route.app = _wrap(route.app, middleware)
        self._app.router.routes.append(route)
        ROUTES.record(RouteSpec(path=path, methods=methods, endpoint=endpoint))

    def group(self, prefix: str, *middlewares: Any) -> "Router":
        """创建继承当前前缀和中间件的子组：api.group("users").get("/{id}", h)。"""
        return Router(self._app, join_prefix(self.prefix, prefix), [*self._middlewares, *middlewares])

    def use(self, *middlewares: Any) -> "Router":
        """给当前组和之后创建的子组添加中间件。"""
        self._middlewares.extend(middlewares)
        return self

    def get(self, pattern: str, endpoint: Callable[..., Any], *middlewares: Any, **kwargs: Any) -> None:
        self._register(["GET"], pattern, endpoint, middlewares, **kwargs)

    def post(self, pattern: str, endpoint: Callable[..., Any], *middlewares: Any, **kwargs: Any) -> None:
        self._register(["POST"], pattern, endpoint, middlewares, **kwargs)

    def put(self, pattern: str, endpoint: Callable[..., Any], *middlewares: Any, **kwargs: Any) -> None:
        self._register(["PUT"], pattern, endpoint, middlewares, **kwargs)

    def patch(self, pattern: str, endpoint: Callable[..., Any], *middlewares: Any, **kwargs: Any) -> None:
        self._register(["PATCH"], pattern, endpoint, middlewares, **kwargs)

    def delete(self, pattern: str, endpoint: Callable[..., Any], *middlewares: Any, **kwargs: Any) -> None:
        self._register(["DELETE"], pattern, endpoint, middlewares, **kwargs)

    def handle(self, pattern: str, endpoint: Callable[..., Any], *middlewares: Any, **kwargs: Any) -> None:
        """注册不区分方法的 endpoint（如 MCP 的 Streamable HTTP）；endpoint 必须是 ASGI 应用。"""
        path = self._full(pattern)
        asgi: Any = _AsgiHolder(endpoint)
        for middleware in reversed([*self._middlewares, *middlewares]):
            asgi = _wrap(asgi, middleware)
        from starlette.routing import Route

        self._app.router.routes.append(Route(path, endpoint=asgi))
        ROUTES.record(RouteSpec(path=path, methods=None, endpoint=endpoint))

    def include_router(self, router: APIRouter) -> None:
        """挂载业务自己的 APIRouter；前缀由业务在自己的 APIRouter 上声明。"""
        for route in router.routes:
            if isinstance(route, BaseRoute):
                path = getattr(route, "path", "")
                methods = sorted(getattr(route, "methods", None) or [])
                ROUTES.record(
                    RouteSpec(
                        path=join_prefix(self.prefix, path),
                        methods=methods or None,
                        endpoint=getattr(route, "endpoint", route),
                    )
                )
        self._app.include_router(router, prefix=self.prefix)


def join_prefix(parent: str, child: str) -> str:
    if not child or child == "/":
        return parent or "/"
    parent = parent.rstrip("/")
    child = "/" + child.strip("/")
    return f"{parent}{child}" if parent else child


__all__ = [
    "APIRouter",
    "BaseRoute",
    "Middleware",
    "MiddlewareFactory",
    "ROUTES",
    "Router",
    "RouteSpec",
    "join_prefix",
]
