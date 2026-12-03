"""模型挂载与连接发布：Mount 登记模型 -> Init 建池迁移 -> ForModel 查表。"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import DeclarativeBase, Session

from .. import logger
from .conf import Cfg
from .driver import DRIVERS, DbRef


class Base(DeclarativeBase):
    """业务模型的基类；所有模型共享同一个 metadata 与 registry。"""


@dataclass
class _Binding:
    engine: str = ""
    database: str = ""


_lock = threading.RLock()
_bindings: dict[type, _Binding] = {}
_engines: dict[DbRef, Engine] = {}
_resolved: dict[type, DbRef] = {}
_frozen = False
_initialized = False


def mount(model: type, *, engine: str | None = None, database: str | None = None) -> None:
    """登记模型类型与数据库归属；必须在 init 前完成，同一模型只能挂载一次。"""
    if not isinstance(model, type) or not issubclass(model, DeclarativeBase):
        raise TypeError(f"orm.mount: model must be a DeclarativeBase subclass, got {model!r}")
    with _lock:
        if _frozen:
            raise RuntimeError("orm.mount: model registration is frozen")
        if model in _bindings:
            raise RuntimeError(f"orm.mount: model {model!r} is already mounted")
        _bindings[model] = _Binding(engine=engine or "", database=database or "")


def _resolve_targets() -> dict[type, DbRef]:
    next_map: dict[type, DbRef] = {}
    for model, binding in _bindings.items():
        engine_name = binding.engine or Cfg.default
        driver = DRIVERS.get(engine_name)
        if driver is None:
            raise ValueError(f"orm.init: model {model!r}: unknown engine {engine_name!r}")
        database = binding.database or driver.default_database()
        if not database:
            raise ValueError(f"orm.init: model {model!r}: empty {engine_name} database")
        next_map[model] = DbRef(engine_name, database)
    return next_map


def init() -> None:
    """建立已挂载模型需要的全部连接，执行增量迁移，再一次性发布 model -> 连接。

    语义是全有或全无：任一库失败就关掉已开的连接并报错，不留半初始化状态。
    调用后挂载被冻结，重复 init 报错。
    """
    global _frozen, _initialized
    log = logger.L("module", "orm")

    with _lock:
        if _initialized:
            raise RuntimeError("orm.init: already initialized")
        next_map = _resolve_targets()
        _frozen = True

    need = sorted({ref for ref in next_map.values()}, key=lambda r: (r.engine, r.database))
    opened: dict[DbRef, Engine] = {}

    def fail(exc: BaseException) -> None:
        for engine in opened.values():
            engine.dispose()
        raise exc

    try:
        for ref in need:
            driver = DRIVERS[ref.engine]
            opened[ref] = driver.open(ref.database)
        if not Cfg.skipautomigrate:
            from .migrate import migrate_models

            migrate_models(opened, next_map)
    except BaseException as exc:
        fail(exc)

    with _lock:
        _engines.update(opened)
        _resolved.update(next_map)
        _initialized = True
    # 表已经建好，此时配置 relationship 不会再触发隐式 create。
    from sqlalchemy.orm import configure_mappers

    configure_mappers()
    log.info("orm initialized", databases=len(opened), models=len(next_map), automigrate=not Cfg.skipautomigrate)


def for_model(model: type | Any) -> Engine:
    """模型类型绑定的引擎；未挂载或未初始化时报错，不兜底到默认库。"""
    cls = model if isinstance(model, type) else type(model)
    with _lock:
        ref = _resolved.get(cls)
        if ref is None:
            raise RuntimeError(f"orm.for_model: model {cls!r} is not mounted or orm is not initialized")
        engine = _engines.get(ref)
    if engine is None:
        raise RuntimeError(f"orm.for_model: database {ref} for model {cls!r} is not initialized")
    return engine


def session(model: type | Any) -> Session:
    """取模型所属连接的 session；业务负责 close（或用 with 语句）。"""
    return Session(bind=for_model(model))


def close() -> None:
    """关闭全部连接；可重复调用。"""
    global _initialized
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
        _initialized = False


def _reset_for_tests() -> None:
    """测试辅助：清空全部进程内状态。"""
    global _frozen, _initialized
    with _lock:
        _bindings.clear()
        _engines.clear()
        _resolved.clear()
        _frozen = False
        _initialized = False
