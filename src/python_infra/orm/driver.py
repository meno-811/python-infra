"""引擎实现：sqlite 与 postgres 的 DSN / 建库 / 引擎工厂。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL

from .conf import Cfg, Pool, PostgresConfig, SqliteConfig

MAINTENANCE_DATABASE = "postgres"


@dataclass(frozen=True)
class DbRef:
    """标识一个数据库：引擎 + 库名（sqlite 为文件路径）。"""

    engine: str
    database: str = ""

    def __str__(self) -> str:
        return f"{self.engine}/{self.database}" if self.database else self.engine


class EngineOpenError(RuntimeError):
    pass


def _pool_kwargs(pool: Pool) -> dict:
    kw: dict = {}
    if pool.maxopen > 0:
        kw["pool_size"] = pool.maxopen
        kw["max_overflow"] = 0
    if pool.maxidle > 0:
        # QueuePool 用 max_overflow 表现“空闲后可临时超额”，这里对齐 Go 的语义：
        # 连接总量上限由 pool_size 决定，空闲连接由 SQLAlchemy 内部回收管理。
        kw.setdefault("pool_size", pool.maxidle)
    if pool.maxlifetime > timedelta(0):
        kw["pool_recycle"] = int(pool.maxlifetime.total_seconds())
    return kw


def _ping(engine: Engine) -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


def open_sqlite(cfg: SqliteConfig, database: str) -> Engine:
    """打开 sqlite 数据库；相对路径以 filepath 为目录，目录不存在时自动创建。"""
    if database.startswith("file:"):
        # 调用方给的完整 DSN，原样交给驱动；URI 模式下参数走 connect_args。
        connect_args: dict = {"uri": True}
        if cfg.busytimeout > 0:
            connect_args["timeout"] = cfg.busytimeout / 1000
        engine = create_engine(f"sqlite://{database}", connect_args=connect_args)
        _ping(engine)
        return engine
    if database == ":memory:":
        engine = create_engine("sqlite://")
        _ping(engine)
        return engine

    path = Path(database)
    if not path.is_absolute():
        path = Path(cfg.filepath) / database
    path.parent.mkdir(parents=True, exist_ok=True)

    kwargs = _pool_kwargs(cfg.pool)
    kwargs.setdefault("connect_args", {})
    if cfg.busytimeout > 0:
        kwargs["connect_args"]["timeout"] = cfg.busytimeout / 1000
    engine = create_engine(URL.create("sqlite", database=str(path)), **kwargs)
    if cfg.journalmode:
        with engine.connect() as conn:
            conn.execute(text(f"PRAGMA journal_mode={cfg.journalmode}"))
            conn.commit()
    _ping(engine)
    return engine


def postgres_url(cfg: PostgresConfig, database: str) -> URL:
    return URL.create(
        "postgresql+psycopg",
        username=cfg.user or None,
        password=cfg.password or None,
        host=cfg.host,
        port=cfg.port,
        database=database,
        query={"sslmode": cfg.sslmode} if cfg.sslmode else {},
    )


def _create_postgres_database(cfg: PostgresConfig, database: str) -> None:
    """用维护库建目标库；并发建库撞上的“已存在”视为成功。"""
    admin = create_engine(postgres_url(cfg, MAINTENANCE_DATABASE), **_pool_kwargs(cfg.pool))
    try:
        with admin.begin() as conn:
            existing = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": database}
            ).first()
            if existing is None:
                conn.execute(text(f'CREATE DATABASE "{quote(database)}"'))
    finally:
        admin.dispose()


def open_postgres(cfg: PostgresConfig, database: str) -> Engine:
    """连接指定数据库；库不存在时自动建库再连。"""
    url = postgres_url(cfg, database)
    engine = create_engine(url, **_pool_kwargs(cfg.pool))
    try:
        _ping(engine)
        return engine
    except Exception as exc:  # noqa: BLE001 - 需要区分“库不存在”与其它连接错误
        error_code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        engine.dispose()
        if error_code != "3D000":
            raise EngineOpenError(f'connect database "{database}": {exc}') from exc
    try:
        _create_postgres_database(cfg, database)
    except Exception as exc:  # noqa: BLE001
        raise EngineOpenError(f'create database "{database}": {exc}') from exc
    engine = create_engine(url, **_pool_kwargs(cfg.pool))
    try:
        _ping(engine)
    except Exception as exc:  # noqa: BLE001
        engine.dispose()
        raise EngineOpenError(f'connect database "{database}" after create: {exc}') from exc
    return engine


class Driver:
    def __init__(self, name: str, default_database: Callable[[], str], open: Callable[[str], Engine]):
        self.name = name
        self.default_database = default_database
        self.open = open


DRIVERS: dict[str, Driver] = {
    "sqlite": Driver("sqlite", lambda: Cfg.sqlite.defaultfilename, lambda db: open_sqlite(Cfg.sqlite, db)),
    "postgres": Driver("postgres", lambda: Cfg.postgres.defaultdb, lambda db: open_postgres(Cfg.postgres, db)),
}


def sqlite_dir(engine: Engine) -> str | None:
    database = engine.url.database
    if not database or database == ":memory:" or database.startswith("file:"):
        return None
    return os.path.dirname(os.path.abspath(database))
