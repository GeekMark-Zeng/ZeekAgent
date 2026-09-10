# ZeekAgent CoreService

基于 Python 3.12、LangGraph、LangChain 和 FastAPI 的本机 Agent 核心服务，仅提供后端能力。

开发状态与已实现范围见 [任务清单](docs/implementation/task-list.md) 和 [实施记录](docs/implementation/progress.md)。完整设计规范见 [文档索引](docs/README.md)；设计中的接口不等于已交付接口。

## 开发环境

在 `CoreService` 目录运行以下命令，需要 Python 3.12 和 uv：

```powershell
uv sync --locked
uv run ruff check src tests
uv run mypy
uv run pytest tests/compatibility
uv build
```

`uv.lock` 固定完整依赖组合。Tavily 和 Brave 搜索都使用核心依赖；Brave 的受控异步适配无需额外安装 langchain-community，旧 `--extra brave` 安装参数保留兼容。不安装 Deep Agents。

隔离命令额外使用 `uv sync --locked --extra sandbox` 安装 Docker SDK，再通过 `zeekagent-sandbox prepare --image ...` 明确下载 Linux 镜像；服务执行时不自动拉取镜像。安装、权限与实际验收边界见[容器执行说明](docs/implementation/containers.md)。

单独安装已构建 wheel 时，可使用 [requirements.lock.txt](requirements.lock.txt) 固定依赖版本。它是从 uv.lock 导出的安装约束，包含可选依赖的版本但不会主动安装这些依赖：

```sh
uv venv --python 3.12
uv pip install -c requirements.lock.txt dist/zeekagent_core-0.1.0.dev0-py3-none-any.whl
# Include the optional container SDK when needed:
uv pip install -c requirements.lock.txt "dist/zeekagent_core-0.1.0.dev0-py3-none-any.whl[sandbox]"
```

## 启动服务

```powershell
uv run --locked zeekagent
# 或使用包入口
uv run --locked python -m zeekagent --host 127.0.0.1 --port 8765
```

默认数据目录为 `~/.zeek`，可用 `--data-dir` 指定独立目录。启动参数也支持 `ZEEK_DATA_DIR`、`ZEEK_HOST`、`ZEEK_PORT`；显式命令行参数优先。只允许回环地址，代理转发头不会改变来源判定。

当前可以调用：

运行时已覆盖设计中的 149 个 HTTP 操作（111 条路径），包括[工作区导入/导出](docs/implementation/workspace-transfer.md)和[显式 Git 写入](docs/implementation/git-writes.md)。完整 V1 仍在按[任务清单](docs/implementation/task-list.md)完成运行分支和交付验收；端点数量一致不代表最终验收通过。

| 地址 | 用途 |
|---|---|
| `GET /api/v1/health` | 实际存储连接与服务版本 |
| `GET /api/v1/capabilities` | 已实现操作及真实能力范围 |
| `/api/v1/workspaces`、`/api/v1/workspaces/{id}` | 注册、稳定分页、读回与版本化重命名 |
| `/api/v1/sessions`、`/api/v1/sessions/{id}` | 会话创建、稳定分页、配置与归档 |
| `GET /api/v1/sessions/{id}/messages`、`GET /api/v1/messages/{id}` | 原始消息历史及单条读回 |
| `GET /api/v1/sessions/{id}/turns`、`GET /api/v1/turns/{id}` | 轮次历史及单条读回 |
| `POST /api/v1/sessions/{id}/turns` | 接受对话任务并由服务在后台执行 |
| `GET /api/v1/messages/search` | 中文/英文关键词检索及范围过滤 |
| `/api/v1/credentials`、`/api/v1/credentials/{id}` | 凭据创建、元数据读回与撤销 |
| `/api/v1/providers`、`/api/v1/providers/{id}` | Provider 创建、有效目录、版本化修改与删除 |
| `GET /api/v1/providers/{id}/models` | 已声明模型的稳定分页，不触发远端发现 |
| `POST /api/v1/providers/{id}/tests`、`GET /api/v1/jobs/{id}` | 显式聊天协议连接测试、持久结果与用量 |
| `POST /api/v1/providers/{id}/models/discover` | 官方 SDK 模型发现，未知能力保持未知，结果单独缓存 |
| `GET /api/v1/runs/{id}`、`GET /api/v1/turns/{id}/runs` | 持久 Run 与轮次运行历史 |
| `GET /api/v1/runs/{id}/snapshot` | 一致业务快照、固定消息分页与续订游标 |
| `GET /api/v1/runs/{id}/questions`、`GET /api/v1/runs/{id}/inputs` | 持久问题、答案和引导状态的固定分页 |
| `POST /api/v1/runs/{id}/cancel`、`POST /api/v1/runs/{id}/inputs` | 取消及安全边界引导 |
| `GET /api/v1/runs/{id}/invocations`、`GET /api/v1/runs/{id}/attempts`、`GET /api/v1/invocations/{id}` | 实际调用、尝试及用量 |
| `GET /api/v1/events` | 服务、会话或 Run 事件流与断线补发 |
| `GET /openapi.json` | 根据当前实现生成的 OpenAPI，区别于 docs 下完整设计规范 |
| `GET /readyz` | 运维就绪检查；依赖不可用时返回 503 |

```powershell
curl.exe http://127.0.0.1:8765/api/v1/health
```

原生本机客户端无需登录。浏览器客户端必须通过 `--allowed-origin http://localhost:3000` 显式配置准确来源；可重复指定。对应环境变量 `ZEEK_ALLOWED_ORIGINS` 接受 JSON 字符串数组，默认空列表；不支持 `*` 或远程来源。不会启动 Swagger/ReDoc 界面。

创建资源需携带 `Idempotency-Key`；修改资源使用读取响应中的 `ETag` 作为 `If-Match`。缺少版本返回 428，旧版本返回 412。会话 PATCH 中省略字段表示保持原值，`model_ref: null` 可明确清空，其他非 nullable 字段不能传 null。

服务使用单 Uvicorn worker、数据目录实例锁、独立业务/框架连接和 SQLite WAL。启动时自动执行包内应用迁移；升级现有数据库前生成一致备份，备份位于数据目录的 `backups/`。

停服后可通过 `zeekagent database --data-dir <目录> backup` 创建备份，通过 `validate`、`restore`、`status`、`activate` 和 `recover` 校验及恢复。恢复只覆盖数据库，保留当前配置/文件；旧任务和未完成配置写入不自动重放，核对报告后才能启用服务。完整步骤及中断回滚见[离线恢复说明](docs/implementation/database-restoration.md)。

配置模型后可通过 HTTP 发起后台对话，配置及调用示例见 [模型接入](docs/implementation/model-integration.md)。同会话串行、跨会话受并发上限约束，客户端断开不取消任务；引导在模型/工具安全边界生效，显式取消会停止在途请求、等待文件工作线程退出并保留部分输出。重启会继续领取已接受的排队任务，执行中断的任务标记为需要恢复核对。当前 Build 已可通过[文件工具](docs/implementation/file-tools.md)读写就绪的受信任本机会话副本，Plan 可读取并写入 .plan 计划文档。普通文件修改使用摘要前置条件和前后快照，未知效果保留恢复核对状态，详见[写入与核对](docs/implementation/file-mutations.md)；本机 Shell 的逐次审批、前后台命令、输出产物与进程管理已接入，见[本机执行](docs/implementation/processes.md)。最新确认检查点的 continue 和持久提问/文件审批可沿原执行线恢复；目录删除、容器、完整 Agent 阶段及历史重放继续实现。

SSE 无游标首次订阅时，Run 回放仍保留的事件，服务/会话从当前时刻开始；后两者先建立流再读取业务资源。重连优先使用非空 `Last-Event-ID`，否则使用 `after`，选中的游标无效时不回退。过期返回 410 和恢复地址，慢客户端超时断开后可补发。凭据只支持系统钥匙环支撑的密文或环境变量引用，不提供主口令和明文备选。

验证命令应按当前改动范围选择；跨平台分发、真实 Provider/MCP 联调及服务功能验收分别记录。仓库提交从 ZeekAgent 根目录执行，提交路径限定为 `CoreService`。
