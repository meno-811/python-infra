"""增量迁移：用 Alembic 的 autogenerate 对比模型与库，只应用差异。

与 Go 版 AutoMigrate 的语义对齐：建缺失的表、补缺失的列和索引。
额外支持：删除已从模型移除的列/表（Alembic 标准行为，SQLite 走 batch 重建）。
不做类型变更（compare_type=False），这是有意与 GORM 保持一致。
"""

from __future__ import annotations

from typing import Any, Iterable

from alembic.autogenerate import produce_migrations
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.operations import ops as alembic_ops
from sqlalchemy import Connection, Engine, MetaData, inspect

from .. import logger
from .driver import DbRef


def _include_object(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    # 库里存在、模型里没有的对象不归我们管（可能是同库的其它应用），不生成 DROP。
    return not (reflected and compare_to is None)


def _metadata_for(tables: Iterable[Any]) -> MetaData:
    md = MetaData()
    for table in tables:
        table.to_metadata(md)
    return md


def _apply(ops: list[alembic_ops.MigrateOperation], op: Operations, conn: Connection) -> None:
    for entry in ops:
        if isinstance(entry, alembic_ops.ModifyTableOps):
            _apply(entry.ops, op, conn)
        elif isinstance(entry, alembic_ops.CreateIndexOp) and _index_exists(conn, entry):
            # Alembic 在 AddColumn 时会顺带建新列的索引，autogenerate 又生成一条
            # CreateIndexOp；SQLite 上会因重复建索引报错，这里跳过已存在的。
            continue
        else:
            op.invoke(entry)


def _index_exists(conn: Connection, entry: alembic_ops.CreateIndexOp) -> bool:
    table = entry.table_name
    if table is None:
        return False
    return any(index["name"] == entry.index_name for index in inspect(conn).get_indexes(table))


def migrate_models(engines: dict[DbRef, Engine], resolved: dict[type, DbRef]) -> None:
    """按连接分组做差异迁移；任一库失败直接抛出，已执行的 DDL 不回滚。"""
    groups: dict[DbRef, list[Any]] = {}
    for model, ref in resolved.items():
        groups.setdefault(ref, []).append(model.__table__)

    log = logger.L("module", "orm")
    for ref in sorted(groups, key=lambda r: (r.engine, r.database)):
        engine = engines[ref]
        metadata = _metadata_for(groups[ref])
        opts = {
            "compare_type": False,
            "compare_server_default": False,
            "include_object": _include_object,
        }
        if ref.engine == "sqlite":
            # SQLite 不支持 ALTER/DROP COLUMN，batch 模式通过重建表实现。
            opts["render_as_batch"] = True
        with engine.begin() as conn:
            context = MigrationContext.configure(conn, opts=opts)
            plan = produce_migrations(context, metadata)
            operations = Operations(context)
            _apply(plan.upgrade_ops.ops, operations, conn)
        log.info("orm models migrated", engine=ref.engine, database=ref.database, models=len(groups[ref]))
