---
status: current
reviewed: 2026-12-15
---

# ZeekAgent CoreService

Python 3.12 + FastAPI + LangGraph/LangChain 的本机单用户 Agent 核心服务，提供 HTTP API 与 SSE，不包含 UI 客户端。一个服务管理多个工作区和会话，客户端断开后已接受任务继续执行。

本地网页验证使用 [Playwright SDK／Chromium](../implementation/core-service/browser-sdk.md)，保留明确选择的 WebKit。浏览器专用 MCP 预设已删除，通用 MCP 继续提供；浏览器运行时在构建阶段准备，任务中不安装或绕过隔离。

当前包版本为 **0.1.0rc2**；当前 API 版本与可用操作见[机器契约](../reference/api/openapi/README.md)。支持会话、通用工作 Agent、工作流、权限审批、工作区变更快照、记忆、MCP、导出和恢复。执行规则见[工作区执行设计](../design/architecture/agent-execution.md)，候选包的原始验收见[历史发布记录](../archive/history/releases/core-service/rc2.md)。

当前运行时使用 `current-26`。已有 `current-11` 至 `current-25` 数据目录需先停止服务，运行 `zeekagent database --data-dir PATH upgrade`。命令在副本上升级协调表与检查点写入格式，验证成功后替换活动库，并输出原库回退目录。`current-10` 使用 `database compact` 完成检查点转换和升级。普通启动遇到旧格式会提示对应的维护命令。[存储与恢复](../implementation/core-service/storage-and-recovery.md)

### 如何核对命令行程序的重启验证

对于明确要求重启后恢复的 Python 命令行任务，请让同一项命名测试通过独立进程运行实际入口，重启后再核对结果。仅断开后重新连接数据库不能证明进程重启。使用 `python -m unittest discover -s tests -v` 时，服务会从所属运行的完整日志核对执行过的测试名，界面预览长度不影响这项检查。若修复后仍需独立复核，主任务的自测结果可以用于说明进度，不能据此宣布验收通过。

## 文档

- [模块职责与通信标准](../design/architecture/core-service-modules.md)、[项目结构](../overview/project-structure.md)、[开发日志与临时产物](development-artifacts.md)
- [文档总索引](../README.md)
- [API 使用约定](../reference/api/api-reference.md)、[操作目录](../reference/api/operations.md)、[字段模型](../reference/api/api-models.md)、[SSE](../reference/api/api-events.md)、[OpenAPI](../reference/api/openapi/README.md)
- [执行实现](../implementation/core-service/single-execution.md)、[当前验证方法](../verification/README.md)
- [客户端指南](studio-client.md)、[Provider 验收方法](../verification/provider-acceptance.md)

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

将返回的 sdk_runtime_ref 填入对应 Provider 配置。随包 SDK 锁按接入与平台声明；当前清单由 `src/data/sdk-runtime-locks/` 维护，其他平台需显式 resolve 并审核本平台计划，见[SDK 安装](../implementation/core-service/provider-runtime.md)。不把第三方 SDK 装入核心环境，也不安装模型服务端或下载模型权重。

Windows 工作区工具使用固定 MXC / PSEC 原生隔离；Linux 容器后端需要显式配置引擎、安装 sandbox extra 并准备固定镜像。两者不是同一个前提，服务不会自动拉取镜像或回退到宿主。见[工作区与工具](../implementation/core-service/workspace-and-tools.md)。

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

创建资源使用 Idempotency-Key，修改资源使用响应 ETag 对应的 If-Match。通过 Provider 管理接口配置具体模型、端点及凭据后，POST sessions 携带首条 input 立即返回 session/run/title_usage/title_job_id，标题在后台生成；后续 POST sessions/{id}/turns 接受后台任务，GET runs/{id}/snapshot 读回一致状态，GET events 订阅 SSE。配置步骤见[模型接入指南](providers-and-models.md)，当前请求体与响应以[API 使用约定](../reference/api/api-reference.md)和[操作目录](../reference/api/operations.md)链接的机器契约为准。

同会话主任务串行，不同会话可并行；模型配置对之后接受的轮次生效，引导在安全边界采用。首次 Run SSE 订阅回放仍保留的事件，服务/会话订阅从当前时刻开始；重连优先 Last-Event-ID，过期后通过快照恢复。图片依据具体模型声明处理，目录静态标注不是硬限制。

## 数据与运维

服务使用单 Uvicorn worker、数据目录实例锁、SQLite WAL、原生 LangGraph Saver/Store 与业务数据库。新建数据库直接使用当前格式，不自动备份并升级旧格式。备份和恢复为显式维护操作；未知外部效果必须核对，不能盲目重发。凭据使用系统钥匙环支撑的密文或环境变量引用，没有明文/主口令备选。

停服后使用 zeekagent database --data-dir PATH 的 backup、validate、restore、status、activate、recover 命令。恢复只处理数据库，不回滚文件或外部效果；审核后显式启用，详见[备份恢复](../implementation/core-service/storage-and-recovery.md)。

支持声明、自动测试和真实账号／平台验证分开记录。验收要求见[当前验证方法](../verification/README.md)，不能用历史候选包或模拟用例代替真实环境验证。

## 命令行任务的验收证据

派给工作区的任务明确要求 Python 命令行程序、没有要求界面时，如果原文未指定文件名，服务会在本次冻结变更中查找唯一的非测试 Python 文件。多个候选、有界面要求或存在前端文件时不以此推断入口。文档检查、数据语义和指定视口的浏览器检查各自保留原要求。

对于命令行事务，使用 `python -m unittest -v` 运行有名称的测试。在同一个测试中通过 `subprocess` 调用真实程序，断言业务结果。需要持久化时，重新启动程序并断言读回状态。测试可以直接调用入口、调用实例方法，或调用在测试内定义的同步辅助函数。引用应包含执行进程、测试路径和测试名，程序和测试都要属于这一项的依赖和同一次只读快照。只有实际执行成功、输出完整且来源可核对的用例能作为证据。

一个进程可以运行多项测试。不同的行为要求需要各自独立的检查，同一方法的多个名称、方法内部的多条断言或另开进程重跑同一方法，都只算一个具名测试。可以在新用例中分别检查重复标识和多个记录对同一实体的引用。

## 开发与验证

在 CoreService 目录：

~~~sh
uv sync --locked
uv run ruff check src tests
uv run python tools/module_boundaries.py
uv run python tools/test_module.py context -- -q
uv run --no-editable --reinstall-package zeekagent-core mypy
uv run pytest tests/compatibility -q
uv build --no-build-isolation
~~~

验证 Windows 桌面服务的进程退出与 SDK 迁移时，在仓库根目录使用已打包的解释器。SDK 迁移会核对解释器所在目录与运行时清单。

~~~powershell
.\StudioClient\desktop-resources\core-runtime\python.exe -I StudioClient/sidecar/tests/test_monitor.py
.\StudioClient\desktop-resources\core-runtime\python.exe -I StudioClient/sidecar/tests/test_sdk_rebase.py
~~~

运行完整测试前使用 `uv sync --locked --all-extras` 保留仓库已有的可选测试依赖；通用 MCP 的模拟测试也会导入 Docker Python 客户端，这不要求启动容器。真实浏览器测试还需要先准备上述 SDK／显式 WebKit 运行时及配对 Electron 宿主。桌面打包验证使用 `StudioClient/scripts/test-sidecar.mjs`，测试不会在任务运行期间安装浏览器。

源码直接位于 `src/`，由 `pyproject.toml` 使用 [Setuptools 目录映射](https://setuptools.pypa.io/en/stable/userguide/package_discovery.html)将其映射为 Python 包 `zeekagent`。开发入口仍为 `uv run zeekagent` 或 `uv run python -m zeekagent`，不依赖手动设置 `PYTHONPATH`。目录调整后先执行 `uv sync --locked` 更新可编辑安装。

类型检查使用上面的 `--no-editable --reinstall-package` 命令：重新安装当前源码生成的包，再按包名检查全部模块，避免 Mypy 将物理目录名 `src` 当作包名，也确保新增模块参与检查。下一次普通 `uv run` 会恢复可编辑安装。

开发仅运行受影响测试。整批交付需要全量时按收集清单和独立进程完成，结果及环境跳过写入明确标为历史的阶段报告；不要把开发命令中的 compatibility 子集当成完整验收。

依赖由 uv.lock 锁定，PEP 517 后端保留四个平台 ripgrep 可执行权限与许可材料。没有 Deep Agents。MCPAdapter 仍处于上游 beta 阶段。主任务、子智能体与工作流使用 LangGraph 1.3.3 的 `astream(version="v2")`。模型回调按请求身份处理增量，工作流按任务命名空间处理节点事件。

服务代码位于 `CoreService/`，正式项目说明集中于根 `Docs/`。能力/API 变化更新当前指南及机器契约，日期限定的实施和验收记录写入 `Docs/archive/`；维护规则见[文档结构](../STRUCTURE.md)。历史接口不构成旧数据兼容承诺。
