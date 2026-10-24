---
status: current
reviewed: 2026-10-24
---

# ZeekAgent CoreService

Python 3.12 + FastAPI + LangGraph/LangChain 的本机单用户 Agent 核心服务，提供 HTTP API 与 SSE，不包含 UI 客户端。一个服务管理多个工作区和会话，客户端断开后已接受任务继续执行。

本地网页验证使用 [Playwright SDK／WebView2](../implementation/core-service/browser-sdk.md)，保留明确选择的 WebKit。浏览器专用 MCP 预设已删除，通用 MCP 继续提供；浏览器运行时在构建阶段准备，任务中不安装或绕过隔离。

当前包版本为 **0.1.0rc2**；维护中的 API 契约为 **1.0.0-rc.89**，操作和模型以[当前机器契约](../reference/api/openapi/openapi.json)为准。支持对话、通用工作 Agent、工作流、权限审批、工作区变更快照、记忆、MCP、导出和恢复。执行规则见[唯一执行体系](../design/architecture/agent-execution.md)，候选包的原始验收见[历史发布记录](../history/releases/core-service/rc2.md)。

应用尚未正式发布，仅支持数据库格式 `current-10`，没有旧格式升级链。格式不匹配时拒绝启动，不自动转换或删除文件；需要全新环境时明确选择空数据目录。过去的清理操作见[历史清理说明](../history/core-service/features/pre-release-cleanup.md)。

## 文档

- [项目结构](../overview/project-structure.md)、[开发日志与临时产物](development-artifacts.md)
- [文档总索引](../README.md)
- [API 参考](../reference/api/api-reference.md)、[字段模型](../reference/api/api-models.md)、[SSE](../reference/api/api-events.md)、[OpenAPI](../reference/api/openapi/README.md)
- [任务清单](../history/core-service/implementation.md)、[发布回归](../verification/core-service/release-regression.md)、[122 项需求](../verification/core-service/acceptance-ledger.md)
- [用户验收手册](../verification/core-service/user-acceptance.md)、[Provider 实际验收矩阵](../verification/provider-acceptance.md)

## 安装

需要 Python 3.12 和 uv。解压候选归档后，用配套 requirements.lock.txt 约束依赖版本：

~~~sh
uv venv --python 3.12
uv pip install -c requirements.lock.txt ./zeekagent_core-0.1.0rc2-py3-none-any.whl
uv pip check
~~~

Windows 命令位于 .venv/Scripts/，macOS/Linux 位于 .venv/bin/。也可先激活虚拟环境后直接执行 zeekagent。

SDK 大型依赖只在明确安装时下载：

~~~sh
zeekagent provider-runtime validate chatdeepseek
zeekagent provider-runtime install chatdeepseek --data-dir ./service-data
~~~

将返回的 sdk_runtime_ref 填入对应 Provider 配置。当前包附带 69 份 Windows SDK 锁和 Apple 的 macOS arm64 锁；其他平台可显式 resolve 生成并审核本平台计划，见[SDK 安装](../history/providers/sdk-runtimes.md)。不把第三方 SDK 装入核心环境，也不安装模型服务端或下载模型权重。

隔离 Shell/MCP 需要另外安装 wheel 的 sandbox extra 和本机 Linux 容器引擎，再通过 zeekagent-sandbox prepare 明确下载镜像；服务运行时不会拉取镜像或回退到宿主执行。见[容器说明](../history/core-service/features/containers.md)。

## 启动与连接

~~~sh
zeekagent --data-dir ./service-data --host 127.0.0.1 --port 8765
~~~

默认数据目录为 ~/.zeek。ZEEK_DATA_DIR、ZEEK_HOST、ZEEK_PORT 可设置默认值，显式参数优先。只允许回环地址，代理头不会改变来源检查。原生本机客户端不需要登录/配对；浏览器必须用 --allowed-origin 明确配置准确本机来源，可重复指定，不支持 *。

~~~sh
curl http://127.0.0.1:8765/api/v1/health
curl http://127.0.0.1:8765/readyz
curl http://127.0.0.1:8765/api/v1/capabilities
curl http://127.0.0.1:8765/openapi.json
~~~

Windows 使用 curl.exe。运行时 /openapi.json 由实际 FastAPI 路由生成；`Docs/reference/api/openapi/` 是版本化规范，两者操作与调用约束受测试核对。不提供 Swagger/ReDoc UI。

创建资源使用 Idempotency-Key，修改资源使用响应 ETag 对应的 If-Match。通过 Provider 管理接口配置具体模型、端点及凭据后，POST sessions 携带首条 input 立即返回 session/run/title_usage/title_job_id，标题在后台生成；后续 POST sessions/{id}/turns 接受后台任务，GET runs/{id}/snapshot 读回一致状态，GET events 订阅 SSE。完整示例见[模型接入](../history/core-service/features/model-integration.md)和[人工验收准备](../verification/core-service/user-acceptance.md)。

同会话主任务串行，不同会话可并行；模型/模式下一轮生效，引导在安全边界采用。首次 Run SSE 订阅回放仍保留的事件，服务/会话订阅从当前时刻开始；重连优先 Last-Event-ID，过期后通过快照恢复。图片依据具体模型声明处理，目录静态标注不是硬限制。

## 数据与运维

服务使用单 Uvicorn worker、数据目录实例锁、SQLite WAL、原生 LangGraph Saver/Store 与业务数据库。新建数据库直接使用当前格式，不自动备份并升级旧格式。备份和恢复为显式维护操作；未知外部效果必须核对，不能盲目重发。凭据使用系统钥匙环支撑的密文或环境变量引用，没有明文/主口令备选。

停服后使用 zeekagent database --data-dir PATH 的 backup、validate、restore、status、activate、recover 命令。恢复只处理数据库，不回滚文件或外部效果；审核后显式启用，详见[备份恢复](../history/core-service/features/database-restoration.md)。

候选版的 Windows 安装/升级及本地自动化证据与真实账号/跨平台验收分开。macOS/Linux、Docker、真实钥匙环/云身份、外部服务和 Apple/Sidecar 由[验收手册](../verification/core-service/user-acceptance.md)逐项记录。已确认的 V2 能力不会在本版伪装为可用。

## 开发与验证

在 CoreService 目录：

~~~sh
uv sync --locked
uv run ruff check src tests
uv run --no-editable --reinstall-package zeekagent-core mypy
uv run pytest tests/compatibility -q
uv build --no-build-isolation
~~~

运行完整测试前使用 `uv sync --locked --all-extras` 保留仓库已有的可选测试依赖；通用 MCP 的模拟测试也会导入 Docker Python 客户端，这不要求启动容器。真实浏览器测试还需要先准备上述 SDK／WebKit／WebView2 运行时。桌面打包验证使用 `StudioClient/scripts/test-sidecar.mjs`，测试不会在任务运行期间安装浏览器。

源码直接位于 `src/`，由 `pyproject.toml` 使用 [Setuptools 目录映射](https://setuptools.pypa.io/en/stable/userguide/package_discovery.html)将其映射为 Python 包 `zeekagent`。开发入口仍为 `uv run zeekagent` 或 `uv run python -m zeekagent`，不依赖手动设置 `PYTHONPATH`。目录调整后先执行 `uv sync --locked` 更新可编辑安装。

类型检查使用上面的 `--no-editable --reinstall-package` 命令：重新安装当前源码生成的包，再按包名检查全部模块，避免 Mypy 将物理目录名 `src` 当作包名，也确保新增模块参与检查。下一次普通 `uv run` 会恢复可编辑安装。

开发仅运行受影响测试。发布时按固定收集清单、独立 pytest 进程分组完成全量，结果及环境跳过写入[回归记录](../verification/core-service/release-regression.md)；不要把开发命令中的 compatibility 子集当成完整验收。

依赖由 uv.lock 锁定，PEP 517 后端保留四个平台 ripgrep 可执行权限与许可材料。没有 Deep Agents。固定的 MCPAdapter/v3 流接口仍处于上游 beta/experimental 阶段，其兼容性由针对性测试约束。

服务代码位于 `CoreService/`，所有项目说明集中在根 `Docs/`；Git 提交从 ZeekAgent 根目录执行。能力/API 变化更新当前指南和机器契约，阶段证据写入[实施历史](../history/core-service/implementation.md)，设计选择写入[决策目录](../design/decisions/current-decisions.md)。[接口变更历史](../reference/api/breaking-changes.md)用于追溯，不是当前版本的旧数据兼容承诺。
