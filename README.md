# python-infra

[go-infra](https://github.com/meno-811/go-infra) 的 Python 移植。它处理配置加载、日志、SQLAlchemy 连接与模型路由、FastAPI 路由挂载、定时任务、MCP 和优雅退出。

**接入项目只需要写领域代码和启动编排，不要把这些基础设施重新实现一遍。**

| Go 版 | 这里 |
| --- | --- |
| `conf` | `python_infra.conf` |
| `logger` | `python_infra.logger` |
| `orm`（GORM） | `python_infra.orm`（SQLAlchemy 2 + Alembic 差值迁移） |
| `api`（ServeMux） | `python_infra.api`（FastAPI + Starlette） |
| `mcp`（go-sdk） | `python_infra.mcp`（官方 MCP Python SDK） |
| `scheduler`（robfig/cron） | `python_infra.scheduler`（APScheduler） |

## 快速开始：在新项目里按 tag 引用（方式 A）

前提：本仓库已推到 GitHub，并且打好了 tag（`git tag v0.1.0 && git push origin v0.1.0`）。之后新项目只需要引用依赖，**不复制任何基础设施代码**。

```bash
uv init myapp && cd myapp
uv add "python-infra @ git+https://github.com/meno-811/python-infra.git@v0.1.0"
```

然后在项目里只写业务代码和启动编排：

```python
# main.py
from dataclasses import dataclass

from python_infra import api, conf, logger


@dataclass
class AppConfig:
    greeting: str = "hello"


config = AppConfig()


def health() -> str:
    return "ok\n"


def hello() -> dict:
    return {"greeting": config.greeting}


def main() -> None:
    conf.mount("app", config, description="应用配置")   # 必须在 load 前
    api.DefaultRouter.get("/health", health)
    api.ApiRouter.group("demo").get("/hello", hello)     # GET /api/demo/hello

    conf.load("./config.yaml")      # 首次运行生成模板并抛 ConfigCreatedError，填好后重跑
    logger.init(logger.Cfg.level)
    api.run()


if __name__ == "__main__":
    main()
```

```bash
uv run python main.py
```

第一次运行会生成 `config.yaml` 并退出，把 `apiserver.port` 等填好后再次运行即可。

升级版本就是换 tag 重新 `uv add`：

```bash
uv add "python-infra @ git+https://github.com/meno-811/python-infra.git@v0.1.1"
```

说明：

- `uv.lock` 会锁定解析到的 commit，等价于 `go.sum`；提交它。
- 用 `@master` 代替 tag 会拉最新提交，版本会漂移，生产环境建议用 tag。
- 私有仓库用 SSH 地址：`git+ssh://git@github.com/meno-811/python-infra.git@v0.1.0`。
- 两个仓库同时开发时改用本地路径依赖：`uv add --editable /path/to/python-infra`。
- 完整编排（数据库、调度器、MCP、优雅退出）见 `demo/domain_demo.py` 与下文「最小启动模板」。

## 对外接口

| 包 | 公开入口 | 用途 | 调用时机 |
| --- | --- | --- | --- |
| `conf` | `mount(section, value, description=...)` | 注册业务配置段（dataclass 实例） | `load` 前 |
| `conf` | `load(path)` | 读 YAML、解码、应用默认值和环境变量 | 启动阶段一次 |
| `logger` | `init(level)` / `L(*pairs, **fields)` / `from_logging` | 全局日志器与子日志器 | `load` 后 |
| `orm` | `Base` | 业务模型基类 | 定义模型时 |
| `orm` | `mount(model, engine=, database=)` | 登记模型与数据库归属 | `init` 前 |
| `orm` | `init()` / `for_model(model)` / `session(model)` / `close()` | 建池、增量迁移、取连接、关闭 | 见启动顺序 |
| `api` | `DefaultRouter` / `ApiRouter` / `group` / `use` / `get/post/put/patch/delete` / `handle` | 分组路由与中间件 | `run` 前 |
| `api` | `run(stop_event)` | 监听 `api.Cfg.host:port` 并优雅关闭 | 启动 HTTP |
| `mcp` | `McpRouter` / `add_tools` / `group` / `new_tool` / `init()` | 同端口 Streamable HTTP MCP | `run` 前 |
| `scheduler` | `mount(name, spec, fn)` / `run(stop_event)` | cron 任务 | `run` 前 |

## 启动顺序

```text
定义业务配置 / 模型 / 任务 / 路由 / MCP 工具
              │
              ▼
     conf.mount / orm.mount / scheduler.mount
     api 路由注册 / mcp 工具注册
              │
              ▼
          conf.load
              │
              ▼
         logger.init
              │
              ▼
           orm.init
              │
              ▼
            mcp.init
              │
              ▼
   scheduler.run（线程）+ api.run（线程/主线程）
              │
              ▼
       设置 stop_event，服务优雅退出
              │
              ▼
           orm.close
```

`mount`/注册必须早于对应的 `init`/`run`，`init` 之后注册表冻结并报错。这不是可选风格，是这套库的契约。

## 最小启动模板

```python
import signal, threading
from dataclasses import dataclass

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from python_infra import api, conf, logger, mcp, orm, scheduler


@dataclass
class AppConfig:
    app_id: str = ""


class User(orm.Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))


def echo(inp: EchoIn) -> EchoOut:          # In/Out 必须是 dataclass 或 pydantic BaseModel
    return EchoOut(text=inp.text)


def register() -> None:
    conf.mount("app", AppConfig(), description="应用配置")   # 必须在 load 前
    orm.mount(User)                                            # 必须在 init 前
    scheduler.mount("heartbeat", "@every 30s", lambda: logger.L().info("beat"))
    api.ApiRouter.group("users").get("/items", list_users)      # /api/users/items
    api.DefaultRouter.get("/health", health)                    # 健康检查没有内置
    mcp.McpRouter.add_tools(mcp.new_tool("echo", "原样返回 text", echo))


def main() -> None:
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    register()
    conf.load("./config.yaml")        # 首次运行生成模板并抛 ConfigCreatedError
    logger.init(logger.Cfg.level)
    orm.init()
    mcp.init()

    worker = threading.Thread(target=scheduler.run, args=(stop,), daemon=True)
    worker.start()
    try:
        api.run(stop_event=stop)
    finally:
        stop.set()
        worker.join()
        orm.close()
```

`demo/domain_demo.py` 和 `demo/init_demo.py` 是完整可运行的版本。

## 配置 `conf`

业务配置是 dataclass，字段的 `metadata={"desc": ...}` 会写进模板注释；`timedelta` 字段支持 `5s`、`500ms`、`1h30m`。

```python
@dataclass
class FeishuConfig:
    app_id: str = ""
    app_secret: str = ""
    ttl: timedelta = timedelta(seconds=30)
    tags: list[str] = field(default_factory=list)

conf.mount("feishu", FeishuConfig(), description="飞书应用配置")
```

首次 `load` 时文件不存在：生成模板、写盘、抛 `ConfigCreatedError`。填好后重跑即可，这是预期行为。

环境变量优先级高于文件，嵌套层级用 `__`，`-` 变 `_`：

| 配置字段 | 环境变量 |
| --- | --- |
| `apiserver.host` | `APISERVER__HOST` |
| `databases.postgres.password` | `DATABASES__POSTGRES__PASSWORD` |
| `feishu.app_id` | `FEISHU__APP_ID` |

解析失败保留文件值，不写零值。YAML 中未声明的 key 被忽略。

## 日志 `logger`

```python
logger.init(logger.Cfg.level)          # load 之后
log = logger.L("module", "orders")     # Go 风格成对字段
log.info("order created", id=42)       # 额外字段
```

输出是 `time=... level=... msg=... key=value`，含空格的转义加引号。不要在模块级缓存 `logger.L()`，否则会早于 `init` 求值。

## 数据库 `orm`

模型用 SQLAlchemy 2.0 风格定义并继承 `orm.Base`；`mount` 只登记归属，`init` 时建池 + 增量迁移：

```python
orm.mount(&User-like)                                            # 默认库
orm.mount(AuditLog, database="audit.db")                         # sqlite 另一个文件
orm.mount(Report, engine="postgres", database="report")         # 单独指定引擎和库
```

- **增量迁移**：用 Alembic 的 autogenerate 对比模型与库，只应用差异——建缺失表、补缺失列与索引、删已移除的列/表。SQLite 走 batch 重建；不做类型变更（对齐 GORM `AutoMigrate`）。
- 库里存在但模型里没有的对象不动（`include_object` 过滤），避免误删同库其它应用的表。
- Postgres 目标库不存在时用维护库 `postgres` 自动建库。
- SQLite 自动建目录，支持 `_busy_timeout` 与 `journal_mode`。
- 全有或全无：任一库连不上就关掉已开连接并抛错。
- `databases.skipautomigrate: true` 跳过迁移，交给独立流程。

`orm` 不封装 CRUD，业务自己写，连接从 `orm.for_model` / `orm.session` 拿：

```python
def load(ctx, session, user_id): ...
    with orm.session(User) as s:
        user = s.get(User, user_id)
        if user is None:
            raise KeyError(user_id)
```

事务用 SQLAlchemy 原生 `with session.begin():`。事务里调用自行取连接的领域方法会绕开当前事务。

## HTTP `api`

```python
orders = api.ApiRouter.group("orders")
orders.get("/items", list_items)              # GET /api/orders/items
orders.get("/items/{id}", get_item)           # GET /api/orders/items/{id}
v1 = orders.group("v1")                       # /api/orders/v1
```

- `pattern` 遵循 Starlette / OpenAPI 语法：`/items/{id}`。
- 组前缀拼接，中间件是 `(app) -> app` 的函数（或 Starlette `Middleware`）；`use` 对当前组及之后创建的子组生效，传给单次注册的只对该路由生效。
- 同一方法 + 同一路径重复注册会直接抛错（Go 版是 ServeMux panic）。
- `handle(pattern, app)` 挂不区分方法的 ASGI 应用（MCP 用）。
- 没有内置健康检查和 OpenAPI 之外的约定；`/docs` 由 FastAPI 提供。
- `api.run` 阻塞运行，`stop_event` 置位后优雅关闭。

## MCP `mcp`

业务只写普通函数，schema 从类型注解生成：

```python
@dataclass
class EchoIn:
    text: str = field(default="", metadata={"desc": "要回显的文本"})

@dataclass
class EchoOut:
    text: str = field(default="", metadata={"desc": "回显的文本"})

def echo(inp: EchoIn) -> EchoOut:
    return EchoOut(text=inp.text)

mcp.McpRouter.add_tools(mcp.new_tool("echo", "原样返回 text", echo))
```

- `In`/`Out` 必须是 dataclass 或 pydantic `BaseModel`；`metadata={"desc": ...}` 生成 `description`。
- 同一组内工具名唯一；`group(name, desc, version)` 创建子组，路由为 `/{父路径}/{name}`，每个组是独立 MCP server。
- 有子组的节点自动多出 `list-groups` 工具，返回直接子组的 `name`/`desc`/`path`。
- `mcp.init()` 必须在 `api.run` 前调用；`/stdio` 未实现。
- 路径取 `mcp.httpstreamroute`（默认 `/mcp`），不在 `/api` 下，和 HTTP 共用端口与生命周期。

## 定时任务 `scheduler`

```python
scheduler.mount("refresh-cache", "0 */5 * * *", refresh_cache)   # 5 段 cron
scheduler.mount("heartbeat", "@every 30s", heartbeat)            # Go 风格间隔
scheduler.mount("six", "0 */5 * * * *", job)                     # 6 段 cron
```

任务名不可重复，表达式错误在 `mount` 时抛出。任务异常被隔离并记录日志，不会让进程退出。`run(stop_event)` 阻塞到置位，停止时等待正在执行的任务。

## 已经踩过的坑（Python 侧差异）

| 注意点 | 说明 |
| --- | --- |
| Alembic 重复建索引 | SQLite 上 `AddColumn` 会顺带建新列索引，autogenerate 又生成一条 `CreateIndex`；`migrate.py` 里跳过已存在的索引 |
| MCP 斜杠重定向 | 用 `Mount` 挂载会把 `/mcp` 重定向到 `/mcp/`；这里直接注册精确 `Route` |
| DNS rebinding 防护 | SDK 默认对 `127.0.0.1` 开启，`TestClient` / 反向代理会被 421 拒；这里显式关闭 |
| 挂载子应用不跑 lifespan | Starlette 只运行顶层 lifespan；`api._lifespan` 统一启动全部 MCP session manager |
| FastAPI 无 per-route 中间件参数 | 构造 `APIRoute` 后按 Starlette 内部方式包装 `route.app` |
| 依赖导入顺序 | `logger`/`orm`/`api`/`mcp` 在 import 时 `conf.mount`；业务只需 `from python_infra import ...` |

## 开发

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
pytest
```

演示：

```bash
PYTHONPATH=src python -m demo.domain_demo
PYTHONPATH=src python -m demo.init_demo
```
