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

验证命令应按当前改动范围选择；跨平台分发、真实 Provider/MCP 联调及服务功能验收分别记录。仓库提交从 ZeekAgent 根目录执行，提交路径限定为 `CoreService`。
