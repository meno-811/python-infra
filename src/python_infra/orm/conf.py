"""数据库连接配置：与 Go 版 databases 段一一对应。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from python_infra import conf


@dataclass
class Pool:
    maxopen: int = field(default=0, metadata={"desc": "最大打开连接数；0 表示使用 SQLAlchemy 默认值"})
    maxidle: int = field(default=0, metadata={"desc": "最大空闲连接数；0 表示使用 SQLAlchemy 默认值"})
    maxlifetime: timedelta = field(default=timedelta(0), metadata={"desc": "连接最长存活时间；0 表示不限"})
    maxidletime: timedelta = field(default=timedelta(0), metadata={"desc": "连接最长空闲时间；0 表示不限"})


@dataclass
class PostgresConfig:
    host: str = field(default="127.0.0.1", metadata={"desc": "数据库服务器地址"})
    port: int = field(default=5432, metadata={"desc": "数据库端口"})
    user: str = field(default="postgres", metadata={"desc": "数据库用户名"})
    password: str = field(default="", metadata={"desc": "数据库密码"})
    defaultdb: str = field(default="postgres", metadata={"desc": "默认数据库名；没有指定库名的模型使用该库"})
    sslmode: str = field(default="disable", metadata={"desc": "SSL 连接模式：disable/allow/prefer/require/verify-ca/verify-full"})
    pool: Pool = field(default_factory=Pool, metadata={"desc": "连接池参数；零值使用默认值"})


@dataclass
class SqliteConfig:
    defaultfilename: str = field(default="app.db", metadata={"desc": "sqlite 默认数据库文件名；没有指定库名的模型使用该文件"})
    filepath: str = field(default="./data/sqlite/", metadata={"desc": "sqlite 数据库文件夹路径（不是文件路径）"})
    busytimeout: int = field(default=5000, metadata={"desc": "等待写锁的毫秒数；0 表示不设置"})
    journalmode: str = field(default="WAL", metadata={"desc": "journal 模式；WAL 允许读写并发，网络文件系统请用 DELETE"})
    pool: Pool = field(default_factory=Pool, metadata={"desc": "连接池参数；零值使用默认值"})


@dataclass
class Config:
    default: str = field(default="sqlite", metadata={"desc": "默认使用的数据库类型；支持 postgres 和 sqlite"})
    skipautomigrate: bool = field(default=False, metadata={"desc": "为 true 时 init 不执行迁移；迁移交给独立流程"})
    postgres: PostgresConfig = field(default_factory=PostgresConfig, metadata={"desc": "postgres 数据库配置"})
    sqlite: SqliteConfig = field(default_factory=SqliteConfig, metadata={"desc": "sqlite 数据库配置"})


Cfg = Config()
conf.mount("databases", Cfg, description="数据库的配置项目")
