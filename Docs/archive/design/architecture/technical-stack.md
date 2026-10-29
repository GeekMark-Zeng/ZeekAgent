---
status: expired
reviewed: 2026-10-13
---

# 当前技术栈与依赖边界

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本页依据当前项目配置、锁文件和源码描述实际技术路线；[最初选型讨论](../../history/design/technical-stack-initial.md)保留候选比较、原决定及后来被替代的部分。精确版本来自锁文件，不把“已锁定”解释为全部真实账号、平台和部署环境均已验收。

## 服务端框架与固定版本

Python要求 `>=3.12,<3.13`。下表为本次审查时的直接固定版本或 `uv.lock` 解析结果；配置变更后以[pyproject.toml](../../../../CoreService/pyproject.toml)、[uv.lock](../../../../CoreService/uv.lock)和[分发约束](../../../../CoreService/requirements.lock.txt)为准。

| 层 | 当前组件/锁定版本 | 实际用途 |
|---|---|---|
| API / ASGI | FastAPI 0.141.1 / Uvicorn 0.52.4 | 本机REST、SSE、资源生命周期及服务启动 |
| Agent循环 | LangChain 1.4.3 | 内层 `create_agent`，模型/工具中间件 |
| 图运行 | LangGraph 1.2.14 | `StateGraph`、子图、Send、interrupt、恢复与事件 |
| 官方SQLite持久层 | langgraph-checkpoint-sqlite 3.1.1 | `AsyncSqliteSaver` / `AsyncSqliteStore` |
| 业务数据库 | SQLAlchemy 2.0.52 / aiosqlite 0.22.1 | 严格业务表与异步短事务 |
| 数据契约 | Pydantic 2.13.5 / jsonschema | 配置、HTTP对象及动态工作流schema校验 |
| 模型适配 | langchain-openai 1.6.7 / langchain-anthropic 1.7.5 | 当前原生模型协议及能力映射 |
| 基础模型SDK | OpenAI 3.8.0 / Anthropic 1.4.0 | 上述适配和模型/Provider能力 |
| MCP | FastMCP 4.0.3 / mcp 2.1.1 | 原生连接、OAuth、远程/本机工具与中断 |
| HTTP | HTTPX 0.28.1 / HTTPCore | 外部目标调用、授权、超时和有界数据读取 |
| 条件表达式 | python-jsonlogic 0.2.0 | 受限布尔/比较/只读取值profile，不执行任意代码 |
| 凭据 | keyring 25.7.0 / cryptography 50.0.1 | 系统主密钥、数据库密文与环境变量引用 |
| 搜索 | langchain-tavily 0.2.18 / Brave薄适配 / vendored ripgrep | Web搜索、受控文件名与内容搜索 |
| 可选Linux容器 | Docker SDK 7.2.0，`sandbox` extra | 本机Docker兼容引擎中的命令和stdio MCP |

服务使用 `StateGraph + create_agent`，没有引入 `deepagents` SDK，也没有另写一套Agent工具循环。Build/UltraBuild参考Deep Agents的上下文治理和协作思想，具体任务身份、归属、安全交接和恢复由现有服务实现。两种开发模式都不设独立 Plan 阶段；方案讨论由普通模型循环处理，强制只读由会话权限保证，见[模式设计](build-modes.md)。

## 当前存储与安全后端

数据库格式为 `current-4`。直接初始化当前元数据、索引和全文检索表；非当前格式拒绝写入，不维护应用Alembic升级链或旧开发格式转换。官方Saver/Store管理自身表，业务仓储和框架连接保持各自职责。正常当前任务的历史、断点、分叉、回放和显式备份恢复继续存在。

用户“固定消息”能力及其专属字段已删除；内部 `retention_pins` 是恢复/分叉/导出依赖引用，仍需保留。流式累计正文保存与搜索去重、必要冻结版本和回执保护见[上下文与存储](../../implementation/core-service/context-and-storage.md)和[存储实验](../../implementation/core-service/stream-storage.md)。

当前执行方式包括明确受信任的本机执行、Windows原生受控隔离，以及可选本机Linux容器。Windows快照命令和只读验证使用随包MXC执行器及受控策略；真实授权、文件归属、摘要比较、操作回执和进程树收束仍由服务共同执行，不能仅凭工具白名单宣称任意程序已安全隔离。

Docker SDK和镜像不是普通服务必需资源：安装extra、引擎和镜像属于明确准备步骤。容器引擎仅接受本机Unix socket或Windows管道，不接入远程TCP/SSH引擎；命令不在运行时自动下载镜像。详细边界见[容器执行](../../history/core-service/features/containers.md)。

`run_validation` 的当前快照隔离能力受Windows和执行配置限制；其他后端不可用时明确受阻，不静默退回无限制宿主。PowerShell映射盘初始化仍有实机限制，启动预检及 `program + argv` 的直接程序路径见[并行命令](../../implementation/core-service/concurrent-commands.md)。本页不声明完成新的跨平台隔离验证。

microVM是[后续必需且暂缓的能力](../../roadmap/microvm-sandbox.md)，尚未纳入当前依赖或执行后端。

## 桌面端与分发

| 层 | 当前版本/锁来源 | 职责 |
|---|---|---|
| 原生应用 | Tauri 2；Cargo声明2.11.5 | 桌面生命周期、IPC、原生能力和可选内置服务 |
| UI | React / React DOM 19.2.0 | 会话、工作流、上下文、轨迹和设置交互 |
| 类型/构建 | TypeScript 7.0.2 / Vite 6.4.2 | 前端检查与静态资源构建 |
| 前端测试 | Vitest 5.0.0 | 组件和状态行为验证 |
| 原生传输 | Rust、reqwest、tokio | HTTP、SSE和文件传输；React不直接连接CoreService |
| 服务分发 | setuptools 84.0.0、uv、wheel、Sidecar装配 | Python包映射、运行时资源及桌面内置服务 |

具体解析版本见[前端锁](../../../../StudioClient/package-lock.json)、历史 `StudioClient/src-tauri/Cargo.toml`（基线 `813999d`）与历史 `StudioClient/src-tauri/Cargo.lock`（基线 `813999d`）。核心服务的wheel与桌面内置Python环境是不同交付物，不能由wheel可构建推定桌面离线安装和全部Provider运行时已验收。

开发使用pytest/pytest-asyncio、Ruff、Mypy、TypeScript、Vitest和Rust测试；运行范围遵守仓库测试政策。`compatibility` 测试分类核对当前固定框架契约，与已经删除的软件旧数据兼容层不同。

## 代码及证据入口

- [服务组装](../../../../CoreService/src/modules/service/bootstrap.py)、[主图](../../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py)、[模型工厂](../../../../CoreService/src/modules/capabilities/models/internal/integrations/models.py)。
- [数据库格式](../../../../CoreService/src/modules/storage/internal/persistence/database_schema.py)、[原生受控进程](../../../../CoreService/src/modules/capabilities/processes/internal/integrations/workspace_process.py)、[验证能力](../../../../CoreService/src/modules/agent/internal/runtime/validation_capability.py)。
- [客户端架构](studio-client.md)、[Provider运行机制](../../../implementation/core-service/provider-runtime.md)、[发布验收导航](../../verification/README.md)。

本轮为文档核对，没有新增依赖、安装沙箱、调用付费模型或重新执行供应商/平台验收。原研究中的API与选型理由按记录日期理解；后续升级需核对锁文件、公开契约及相关行为测试。
