"""python-infra：Go 版 go-infra 的 Python 移植。

启动顺序与 Go 版一致：
    mount 业务配置 / 模型 / 任务 / 路由 / MCP 工具
      -> conf.load -> logger.init -> orm.init -> mcp.init
      -> scheduler.run + api.run（共享一个关闭事件）
      -> orm.close
"""
