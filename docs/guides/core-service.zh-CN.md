---
status: current
reviewed: 2026-12-22
---

# 单独运行 CoreService

[English](core-service.md) · [使用手册](../README.zh-CN.md)

Studio 默认管理内置服务。开发 HTTP 接口、调试服务或使用独立测试库时，可单独启动。

~~~powershell
npm run core:setup
npm run core:cli -- --version
npm run core:dev
~~~

`core:setup` 按 Cargo 锁文件构建原生程序。独立服务默认使用 `.dev/core-service/local`。可传入 `--data-dir`，相对路径从仓库根目录解析。启动命令不会升级或覆盖旧库。选择历史数据前请阅读[数据恢复指南](recovery.zh-CN.md)。

### 在第二个终端检查就绪状态

~~~powershell
Invoke-RestMethod http://127.0.0.1:8765/readyz
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/capabilities
~~~

需要其他端口时，运行 `npm run core:dev -- --port 8766`，把 Studio 外部连接指向对应的本机回环地址。用 Ctrl+C 停止独立服务。同一份数据目录只能由一个服务占用。

### 运行时工具

`npm run core:cli -- provider-runtime --help` 查看本地适配器检查方式。`npm run core:cli -- database --help` 查看离线维护命令。运行 `npm run core:cli -- health` 或 `npm run core:cli -- workspaces` 核对服务状态。需要其他端口时，在子命令前加 `--endpoint 127.0.0.1:8766`。

[HTTP 服务](../reference/api/api-reference.zh-CN.md)只在回环地址运行。保留 Host 和 Origin 检查。
