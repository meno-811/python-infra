"""api：分组前缀、组级中间件、重复注册、启动清单、精确路径。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import PlainTextResponse

from python_infra.api.router import Router, join_prefix


def tagging(tag: str, hits: list[str]):
    class Middleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            hits.append(tag)
            return await call_next(request)

    return lambda app: Middleware(app)


@pytest.fixture
def app_and_router():
    from fastapi import FastAPI

    app = FastAPI()
    return app, Router(app), []


def test_join_prefix():
    assert join_prefix("/api", "users") == "/api/users"
    assert join_prefix("/api", "/users/") == "/api/users"
    assert join_prefix("", "users") == "/users"
    assert join_prefix("/api", "/") == "/api"


def test_group_prefix_nesting(app_and_router):
    app, router, _ = app_and_router

    def handler():
        return {"ok": True}

    router.group("orders").group("v1").get("/items", handler)
    with TestClient(app) as client:
        assert client.get("/orders/v1/items").status_code == 200


def test_group_middleware_applies_to_descendants(app_and_router):
    app, router, hits = app_and_router

    def handler():
        return {"ok": True}

    group = router.group("scoped", tagging("group", hits))
    group.get("/direct", handler)
    group.group("child").get("/nested", handler)
    with TestClient(app) as client:
        client.get("/scoped/direct")
        client.get("/scoped/child/nested")
    assert hits == ["group", "group"]


def test_route_level_middleware_only_for_that_route(app_and_router):
    app, router, hits = app_and_router

    def handler():
        return {"ok": True}

    router.get("/a", handler, tagging("route", hits))
    router.get("/b", handler)
    with TestClient(app) as client:
        client.get("/a")
        client.get("/b")
    assert hits == ["route"]


def test_duplicate_route_raises(app_and_router):
    _, router, _ = app_and_router

    def handler():
        return {}

    router.get("/dup", handler)
    with pytest.raises(RuntimeError):
        router.get("/dup", handler)


def test_routes_are_inventory_recorded(app_and_router):
    from python_infra.api.router import ROUTES

    _, router, _ = app_and_router
    before = len(ROUTES.specs)

    def handler():
        return {}

    router.group("inv").post("/x", handler)
    assert [s.describe() for s in ROUTES.specs[before:]] == ["POST /inv/x"]


def test_handle_mounts_exact_asgi_path(app_and_router):
    app, router, _ = app_and_router

    async def asgi(scope, receive, send):
        assert scope["path"] == "/mcp"
        await PlainTextResponse("mcp")(scope, receive, send)

    router.handle("/mcp", asgi)
    with TestClient(app) as client:
        response = client.post("/mcp")
        assert response.status_code == 200
        assert response.text == "mcp"
