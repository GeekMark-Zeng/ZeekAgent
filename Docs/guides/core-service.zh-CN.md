---
status: current
reviewed: 2026-12-19
---

# 单独运行 CoreService

[English](core-service.md) · [使用手册](../README.zh-CN.md)

Studio 默认管理内置服务。开发 HTTP 接口、调试服务或使用独立测试库时，可单独启动。

~~~powershell
npm run core:setup
npm run core:cli -- --version
npm run core:dev
~~~

`core:setup` 在 CoreService 内运行 `uv sync --locked`。其他命令使用已有的 Python 3.12 虚拟环境。独立服务默认数据路径为 `.dev/core-service/local`。长期保存数据请用 `--data-dir` 指定绝对路径。相对参数以 CoreService 为基准解析。

### 在第二个终端检查就绪状态

~~~powershell
Invoke-RestMethod http://127.0.0.1:8765/readyz
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/capabilities
~~~

需要其他端口时，运行 `npm run core:dev -- --port 8766`，把 Studio 外部连接指向对应的本机回环地址。用 Ctrl+C 停止独立服务。同一份数据目录只能由一个服务占用。

### 运行时工具

安装可选服务商 SDK 前运行 `npm run core:cli -- provider-runtime --help`。用 `npm run core:cli -- database --help` 查看离线命令。维护 Studio 数据库时使用[随包解释器](recovery.zh-CN.md)。

[HTTP 服务](../reference/api/api-reference.zh-CN.md)只在回环地址运行。保留 Host 和 Origin 检查。
