# ZeekAgent CoreService

基于 Python 3.12、LangGraph、LangChain 和 FastAPI 的本机 Agent 核心服务，仅提供后端能力。

开发状态与已实现范围见 [任务清单](docs/implementation/task-list.md) 和 [实施记录](docs/implementation/progress.md)。完整设计规范见 [文档索引](docs/README.md)；设计中的接口不等于已交付接口。

## 开发环境

在 `CoreService` 目录运行以下命令，需要 Python 3.12 和 uv：

```powershell
uv sync --locked
uv run ruff check .
uv run mypy
uv run pytest tests/compatibility
uv build
```

`uv.lock` 固定完整依赖组合。需要 Brave 可选适配包时使用 `uv sync --locked --extra brave`。不安装 Deep Agents。

## 启动服务

```powershell
uv run --locked zeekagent
# 或使用包入口
uv run --locked python -m zeekagent --host 127.0.0.1 --port 8765
```

默认数据目录为 `~/.zeek`，可用 `--data-dir` 指定独立目录。启动参数也支持 `ZEEK_DATA_DIR`、`ZEEK_HOST`、`ZEEK_PORT`；显式命令行参数优先。只允许回环地址，代理转发头不会改变来源判定。

当前可以调用：

| 地址 | 用途 |
|---|---|
| `GET /api/v1/health` | 实际存储连接与服务版本 |
| `GET /api/v1/capabilities` | 已实现操作及真实能力范围 |
| `GET /openapi.json` | 根据当前实现生成的 OpenAPI，区别于 docs 下完整设计规范 |
| `GET /readyz` | 运维就绪检查；依赖不可用时返回 503 |

```powershell
curl.exe http://127.0.0.1:8765/api/v1/health
```

原生本机客户端无需登录。浏览器客户端必须通过 `--allowed-origin http://localhost:3000` 显式配置准确来源；可重复指定。对应环境变量 `ZEEK_ALLOWED_ORIGINS` 接受 JSON 字符串数组，默认空列表；不支持 `*` 或远程来源。不会启动 Swagger/ReDoc 界面。

服务使用单 Uvicorn worker、数据目录实例锁、独立业务/框架连接和 SQLite WAL。启动时自动执行包内应用迁移；升级现有数据库前生成一致备份，备份位于数据目录的 `backups/`。当前尚未实现会话、运行队列及工具执行，能力接口将其报告为空；后续按清单增量开放。

验证命令应按当前改动范围选择；跨平台分发、真实 Provider/MCP 联调及服务功能验收分别记录。仓库提交从 ZeekAgent 根目录执行，提交路径限定为 `CoreService`。
