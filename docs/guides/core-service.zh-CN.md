---
status: current
reviewed: 2026-12-29
---

# 单独运行 CoreService

[English](core-service.md) · [使用手册](../README.zh-CN.md)

Studio 默认管理内置服务。开发 HTTP 接口、调试服务或使用独立测试库时，可单独启动。

| 目的 | 启动方式 | 如何连接 |
| --- | --- | --- |
| 正常使用工作台 | `npm start` | Studio 管理内置服务和动态端口 |
| 调试 HTTP 与 CLI | `npm run core:dev` | 单独启动，默认回环端口 8765 |
| 核对迁移候选库 | [只读核对流程](recovery.zh-CN.md) | 使用已确认的独立目录和明确的只读参数 |

## 从仓库根目录启动

~~~powershell
npm run core:setup
npm run core:cli -- --version
npm run core:dev
~~~

`core:setup` 按 Cargo 锁文件构建原生程序。独立启动时，先读取 `--data-dir`，其次读取 `ZEEK_DATA_DIR`，两者均未指定时使用 `.dev/core-service/local`。相对路径从仓库根目录解析。迁移后的只读核对必须显式传入 `--data-dir`。启动命令不会升级或覆盖旧库。选择历史数据前请阅读[数据恢复指南](recovery.zh-CN.md)。

## 在第二个终端检查就绪状态

~~~powershell
Invoke-RestMethod http://127.0.0.1:8765/readyz
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/capabilities
~~~

依次核对三件事。`/readyz` 能否响应，健康接口是否报告降级，能力接口是否列出任务需要的后端。启用了不可用的容器后端时，界面可能仍能连接。先处理后端问题，不要把任务切到权限更大的执行环境。

需要其他端口时，运行 `npm run core:dev -- --port 8766`，把 Studio 外部连接指向对应的本机回环地址。用 Ctrl+C 停止独立服务。同一份数据目录只能由一个服务占用。

## 运行时工具

`npm run core:cli -- provider-runtime --help` 查看本地适配器检查方式。`npm run core:cli -- database --help` 查看离线维护命令。运行 `npm run core:cli -- health` 或 `npm run core:cli -- workspaces` 核对服务状态。需要其他端口时，在子命令前加 `--endpoint 127.0.0.1:8766`。

[HTTP 服务](../reference/api/api-reference.zh-CN.md)只在回环地址运行。保留 Host 和 Origin 检查。

## 浏览工作区和会话

`workspaces` 和 `sessions` 每次返回一页 JSON，默认 50 条。首次查询可用 `--limit` 指定每页 1 到 200 条。在 PowerShell 中使用 npm 的静默模式，确保 `ConvertFrom-Json` 只收到 JSON。

~~~powershell
$first = npm.cmd run --silent core:cli -- workspaces --archived false --limit 20 | ConvertFrom-Json
$first.items | Select-Object id, name
if ($first.next_cursor) {
    npm.cmd run --silent core:cli -- workspaces --archived false --cursor $first.next_cursor
}
if ($first.items.Count) {
    npm.cmd run --silent core:cli -- sessions --workspace $first.items[0].id --limit 20
}
~~~

翻页时保留原筛选条件，把 `next_cursor` 传给 `--cursor`。值为 `null` 时已到最后一页。把返回的 `snapshot_cursor` 传给 `--snapshot-cursor`，可按原来的每页条数重新查看第一页。快照过期后，去掉两个游标重新查询。

省略 `--archived` 会同时列出已归档和未归档的条目。只看已归档条目可用 `--archived`，只看未归档条目可用 `--archived false`。`--deleted` 只返回已删除条目的维护元数据。查看某个会话直接派生的子会话时，用 `--parent-session` 指定父会话 ID。

[HTTP 操作](../reference/api/api-reference.zh-CN.md) · [事件续读](../reference/api/api-events.zh-CN.md) · [数据与日志](development-artifacts.zh-CN.md) · [服务内部](../architecture/core-service-rust.zh-CN.md)
