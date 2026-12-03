"""demo/init-demo：模型生命周期与领域 CRUD，对应 Go 版 init-demo。"""

from __future__ import annotations

import secrets

from sqlalchemy import String
from sqlalchemy.orm import Mapped, Session, mapped_column

from python_infra import conf, logger, orm


class AppDB(orm.Base):
    __tablename__ = "app_db"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    dsn: Mapped[str] = mapped_column(String(255))


def create(session: Session, row: AppDB) -> None:
    if not row.name:
        raise ValueError("name is empty")
    session.add(row)
    session.commit()
    logger.L("module", "main").info("app created", id=row.id, name=row.name)


def load(session: Session, row_id: str) -> AppDB:
    row = session.get(AppDB, row_id)
    if row is None:
        raise KeyError(f"app {row_id}: not found")
    return row


def update(session: Session, row: AppDB) -> None:
    session.merge(row)
    session.commit()


def delete(session: Session, row_id: str) -> None:
    row = session.get(AppDB, row_id)
    if row is not None:
        session.delete(row)
        session.commit()


def run() -> None:
    conf.load("./config.yaml")
    logger.init(logger.Cfg.level)

    orm.mount(AppDB, database="feishu")
    orm.init()
    try:
        with orm.session(AppDB) as session:
            row = AppDB(id="demo-" + secrets.token_hex(4), name="test", dsn="example")
            create(session, row)
            row.name = "test2"
            update(session, row)
            loaded = load(session, row.id)
            print("loaded:", loaded.id, loaded.name, loaded.dsn)
            delete(session, row.id)
    finally:
        orm.close()


if __name__ == "__main__":
    run()
