"""orm：挂载/冻结/ForModel、增量迁移（建表、加列、加索引、删列、跨库分池）。"""

from __future__ import annotations

import pytest
from sqlalchemy import String, inspect
from sqlalchemy.orm import Mapped, mapped_column

from python_infra import logger, orm
from python_infra.orm.migrate import _metadata_for


@pytest.fixture(autouse=True)
def clean(tmp_path):
    orm._reset_for_tests()
    orm.Base.metadata.clear()
    logger.init("error")
    orm.Cfg.default = "sqlite"
    orm.Cfg.sqlite.filepath = str(tmp_path)
    yield
    orm.close()
    orm._reset_for_tests()
    orm.Base.metadata.clear()
    orm.Cfg.sqlite.filepath = "./data/sqlite/"


def test_init_requires_mount_and_for_model_rejects_unknown():
    orm.init()
    with pytest.raises(RuntimeError):
        orm.for_model(object)


def test_mount_freezes_after_init_and_rejects_duplicates():
    class A1(orm.Base):
        __tablename__ = "a"
        id: Mapped[int] = mapped_column(primary_key=True)

    orm.mount(A1)
    with pytest.raises(RuntimeError):
        orm.mount(A1)
    orm.init()
    class B1(orm.Base):
        __tablename__ = "b"
        id: Mapped[int] = mapped_column(primary_key=True)
    with pytest.raises(RuntimeError):
        orm.mount(B1)


def test_initial_migration_creates_tables_and_data_round_trips():
    class User1(orm.Base):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String(64))

    orm.mount(User1)
    orm.init()
    with orm.session(User1) as s:
        s.add(User1(id=1, name="alice"))
        s.commit()
        assert s.get(User1, 1).name == "alice"
    assert inspect(orm.for_model(User1)).get_table_names() == ["users"]


def test_incremental_migration_adds_column_and_index():
    class UserV1(orm.Base):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String(64))

    orm.mount(UserV1)
    orm.init()
    with orm.session(UserV1) as s:
        s.add(UserV1(id=1, name="alice"))
        s.commit()
    orm.close()
    orm._reset_for_tests()
    orm.Base.metadata.clear()

    class UserV2(orm.Base):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String(64))
        email: Mapped[str | None] = mapped_column(String(128), index=True)

    orm.mount(UserV2)
    orm.init()
    engine = orm.for_model(UserV2)
    inspector = inspect(engine)
    assert "email" in {c["name"] for c in inspector.get_columns("users")}
    assert "ix_users_email" in {i["name"] for i in inspector.get_indexes("users")}
    # 已有数据保留，新列可写
    with orm.session(UserV2) as s:
        assert s.get(UserV2, 1).name == "alice"
        s.get(UserV2, 1).email = "a@example.com"
        s.commit()
        assert s.get(UserV2, 1).email == "a@example.com"


def test_skip_automigrate_does_not_create_tables():
    class User2(orm.Base):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)

    orm.Cfg.skipautomigrate = True
    try:
        orm.mount(User2)
        orm.init()
        assert inspect(orm.for_model(User2)).get_table_names() == []
    finally:
        orm.Cfg.skipautomigrate = False


def test_unknown_engine_fails_before_freeze():
    class User3(orm.Base):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)

    orm.mount(User3, engine="mysql")
    with pytest.raises(ValueError, match="unknown engine"):
        orm.init()
    # 参数错误在冻结之前返回，修正后可以重试
    orm._reset_for_tests()


def test_models_can_live_in_separate_sqlite_files():
    class A2(orm.Base):
        __tablename__ = "a"
        id: Mapped[int] = mapped_column(primary_key=True)

    class B2(orm.Base):
        __tablename__ = "b"
        id: Mapped[int] = mapped_column(primary_key=True)

    orm.mount(A2, database="one.db")
    orm.mount(B2, database="two.db")
    orm.init()
    assert orm.for_model(A2) is not orm.for_model(B2)
    assert inspect(orm.for_model(A2)).get_table_names() == ["a"]
    assert inspect(orm.for_model(B2)).get_table_names() == ["b"]


def test_metadata_for_copies_only_selected_tables():
    class A3(orm.Base):
        __tablename__ = "a"
        id: Mapped[int] = mapped_column(primary_key=True)

    class B3(orm.Base):
        __tablename__ = "b"
        id: Mapped[int] = mapped_column(primary_key=True)

    md = _metadata_for([A3.__table__])
    assert set(md.tables) == {"a"}
