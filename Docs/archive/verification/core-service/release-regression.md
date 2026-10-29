---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 本地全服务回归与发布缺口

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [任务清单](../../history/core-service/implementation.md) · [需求台账](acceptance-ledger.md) · [实施记录](../../history/core-service/implementation.md)

## 2026-09-16：当前发布候选结论

2026-09-16 RLS02–RLS04 收尾：固定清单 3,442 项全部执行，合并结果 3,434 通过、8 项环境跳过；另新增 OpenAPI YAML/JSON 契约测试 1 项通过，共 3,435 个不同场景通过。无未执行项、无重复计数的基线场景、无未解决失败。组合执行的一项 5 秒等待超时已单独复核通过；首次失败和复核都保留，不写成一次零失败运行。

原生 SDK 大组的 77,952 字符参数超出 Windows 启动限制，尚未执行测试就启动失败；该组按同一固定清单分为 7 个参数文件续跑。其余组没有重复，全量共使用 33 个 pytest 进程（不含定向复核和新增契约测试）。发布证据保留用例身份、初始状态、复核和跳过原因。

复现时先运行 pytest --collect-only -q，只保留 tests/ 开头且含 :: 的用例 ID；将固定清单每约 100 项写入独立参数文件，再以 python -m pytest -q --tb=short -p no:cacheprovider --junitxml=result.xml @cases.args 分组执行。每行保持完整 ID（包括参数中的空格或 ::），不要展开成超长 Windows 命令行。设置 ZEEK_TEST_SDK_DATA 指向显式安装的 SDK 环境；比较所有结果 ID 与原清单后，只定向复核失败项。

8 项跳过见下表，均属于用户已授权移交的实机条件；没有因缺少 SDK 安装而跳过内置接入。全部 69 个 Windows SDK 环境及核心基础/可选依赖检查通过。ruff 与 Windows/Linux/macOS 平台类型检查均通过（每种平台 534 个源码文件；类型检查不代表该 OS 实机运行）。

| 跳过场景 | 原因 / 交接 |
|---|---|
| tests/integrations/test_container_external.py::test_real_container_duplex_stream_preserves_read_only_mount | 需要实际 Docker 引擎及不可变镜像；UA03 |
| tests/integrations/test_container_external.py::test_real_container_has_only_copy_write_access_and_no_network | 需要实际 Docker 引擎及不可变镜像；UA03 |
| tests/integrations/test_container_external.py::test_real_container_guard_ends_descendants_when_service_lease_expires | 需要实际 Docker 引擎及不可变镜像；UA03 |
| tests/integrations/test_container_external.py::test_real_container_proxy_reaches_only_its_approved_host_target | 需要实际 Docker 引擎及不可变镜像；UA03 |
| tests/integrations/test_file_reads.py::test_link_read_is_denied_and_search_never_traverses_it | 本机无创建符号链接权限；UA09 |
| tests/persistence/test_workspace_capture.py::test_unexcluded_symlink_is_rejected | 本机无创建符号链接权限；UA09 |
| tests/security/test_permissions.py::test_following_link_outside_workspace_differs_from_deleting_the_link | 本机无创建符号链接权限；UA09 |
| tests/security/test_permissions.py::test_plan_directory_link_cannot_extend_the_plan_write_exception | 本机无创建符号链接权限；UA09 |

API 为 rc.67：151 操作/113 路径/313 Schema；YAML/JSON 一致且有持续回归。122 个稳定需求 ID 顺序一致，77 个代表测试文件均纳入本次清单。83 项 Provider、70 个 SDK、18 种协议与文档对应，已有设计中的 V2/UI 范围没有改动。

候选 wheel 8,530,769 字节，含 630 项源码/数据/原生资产及 70 份 SDK 锁。干净基础安装 123 包、sandbox extra 后 124 包的依赖检查通过；实际旧 wheel 升级、Store/会话保留、备份/恢复及安装后的原生 worker/ripgrep 已验证。sdist 可重新构建同内容 wheel；最终包与实际演练包仅 README 生成的 METADATA/RECORD 不同，全部运行代码/数据字节一致。

本机可完成的开发与发布检查已收尾，没有已知未实现的 V1 代码任务。正式发布仍需[用户验收](user-acceptance.md)中适用的账号、设备、平台及许可确认；没有将这些项目标为通过，也未上传或发布到外部服务。材料与校验和见[候选版交付](../../history/releases/core-service/README.md)。

## 历史记录

以下内容按当时阶段保留；当前状态以上节为准，旧剩余百分比不再适用于当前交付。

2026-09-14，I25i / I26g5。此页区分已获得的本地证据与仍需完成的发布工作，不改变 V1 范围。

## 本轮回归结果

原始基线收集 2,528 个场景，包含此前已安装的独立 SDK。单进程执行在 300 个进度标记附近出现显著内存增长和回收停顿，停止后没有从头再跑；保留已确认的 298 个通过和 1 个失败，其余场景分 14 组继续。其间新增 7 个 ModelScope 参数场景，续跑实际覆盖 2,236 个场景，结果为 2,225 通过、3 个失败/错误、8 个环境跳过。

四个失败场景均已处理并定向重跑通过，因此这份基线的合并结果为 **2,535 个不同场景：2,527 通过、8 跳过**。这是中断后续跑和失败复核的合并证据，不是一次从头到尾通过的单进程结果。之后的 Shroud、Interfaze、事务队列新增场景另外定向运行，不重复计入这份基线数字。

| 发现 | 处理和实际验证 |
|---|---|
| NVIDIA HTTP Run 场景在组合执行中失败 | 独立重跑通过；不凭单次复现失败修改原生 SDK，也不宣称已证明具体根因 |
| 旧输入上限测试依赖共用 fixture 的默认值 | 测试显式设定其要验证的 2,048 输入额度；保留降低输出上限不能扩大旧输入额度的断言，失败场景重跑通过 |
| Shell 快照证据准备触发 SQLite 写锁超时，另一个后台 Shell 场景未成功 | 原场景独立重跑均通过；另写确定性同服务并发写测试先复现，再增加下述本地写入排队；相关事务、Shell、任务、审批、记忆和工作流共 99 个不同场景通过 |
| 单进程 pytest 累计内存/回收停顿 | 观察到测试收尾处的 `gc.collect()`，将未确认场景分组执行；清理忽略目录中的陈旧巨大 pytest 缓存。不将此操作表述为修复了生产服务内存泄漏；单进程测试环境问题仍需另行定位 |

八个跳过均保留：四个真实 Docker 容器测试缺少引擎/镜像，四个符号链接场景缺少本机所需权限。测试使用的模拟远端、原生 SDK 进程和真实回环 MCP 服务不等同于供应商在线账号验收。

基线运行命令为 `python -m pytest -q --tb=short --junitxml=...`，SDK 数据目录由 `ZEEK_TEST_SDK_DATA` 显式指定；续跑按原收集列表中未确认节点分组，关闭 pytest 缓存。被忽略的本机日志在 仓库根目录 `.dev/core-service/{logs,reports}/imported/tmp/provider-resolution/`，后续专项在 `.dev/core-service/{logs,reports}/imported/tmp/provider-final/`。这些路径是本次证据的本机位置，不是分发包的一部分；CI/其他机器需重新生成自己的验收证据。

## 业务写入排队

同一个 Database 实例的业务写事务现在先等待异步锁，再打开连接并执行 `BEGIN IMMEDIATE`。这样，同服务内部排队的写入不会提前占用 SQLite 的跨连接 busy timeout；读操作仍使用原有路径。排队取消会释放等待者，提交或回滚后才交还写入资格。

直接嵌套以及继承活动事务上下文的子任务若再次打开写事务，明确返回 `DEPENDENCY_CONFLICT`，调用方应复用当前 Transaction，防止等待自己释放锁。独立请求的上下文按队列等待。

此队列只覆盖该 Database 的业务写入。原生 LangGraph Saver、Store 和其他进程/连接仍有各自的事务与 SQLite 锁行为；不能据此承诺所有锁冲突都消失。没有重试整个业务动作或外部副作用，没有修改原生框架内部实现，没有数据库迁移或公共 HTTP 字段变化。

复现及回归入口：[本地写入队列](../../../../CoreService/tests/persistence/test_local_write_queue.py)、[事务与幂等](../../../../CoreService/tests/persistence/test_transactions.py)、[Shell 收据](../../../../CoreService/tests/runtime/test_shell_receipt_recovery.py)、[Shell 工具](../../../../CoreService/tests/runtime/test_shell_tools.py)。新增复现修复前为 3 失败 / 1 通过；修复后首组 35 个、任务/审批/记忆/工作流组 64 个场景通过。没有为同一批再次运行全量测试。

## 任务清单核对

下列父任务已有对应子项实现，本轮基线覆盖了其代表入口，撤去停留在早期阶段的未完成标记：

| 父任务 | 当前实现证据 |
|---|---|
| I05 调度、引导、SSE | [运行与恢复](../../history/core-service/context-execution-evolution.md)、[SSE 恢复](../../history/core-service/features/sse-recovery.md)，后续审批/问题恢复已接通 |
| I06 原生纵向执行链 | [对话阶段](../../history/core-service/features/conversation-pipeline.md)、[上下文](../../history/core-service/features/context-provenance.md)、[检查点恢复](../../history/core-service/context-execution-evolution.md) |
| I08 权限、审批、核对 | [权限](../../history/core-service/workspace-tool-evolution.md)、[原生审批](../../history/core-service/features/approvals.md)、[配置恢复](../../history/core-service/features/configuration-continuation.md) |
| I09 工作副本与审核 | [审核应用](../../history/core-service/features/changesets.md)、[文件变更](../../history/core-service/workspace-tool-evolution.md)、[消息分叉](../../history/core-service/features/forks.md)；跨平台文件保真保留 I27 |
| I12 主/子 Agent | [Agent](../../history/core-service/features/agents.md)、[子 Agent](../../history/core-service/features/subagents.md)，包括提及、权限、写冲突与恢复 |
| I14 分叉与重放 | [分叉](../../history/core-service/features/forks.md)、[历史重放](../../history/core-service/context-execution-evolution.md)、[检查点保留](../../history/core-service/features/checkpoint-retention.md) |
| I15 产物、导出、分享实现 | [导出与 Gist](../../history/core-service/features/exports.md)、[结果核对](../../history/core-service/features/operations.md)；在线发布仍由 I26 验收 |
| I18 配置、规则与 Skill | [Skill](../../history/core-service/features/skills.md)、[Plugin](../../history/core-service/features/plugins.md)，包括已接通的导入计划和安装发布 |
| I20 Plugin 导入与安装 | [Plugin](../../history/core-service/features/plugins.md)，包括独立依赖、冻结计划、失败不发布和引用保护 |

勾选只确认原任务的实现和列明的本地验证，不是新增功能量。I07（全目录接入）、I11/I19（真实容器/MCP）、I25/I26（最终联合验收）及 I27（跨平台正式分发）继续保留未完成。

## 距离正式发布

当前 83 项目录中 **52 available / 31 pending**；39 个 SDK worker、13 项核心客户端、55 种条目/协议组合。API 为 rc.54，151 操作、113 路径、304 Schema。

剩余主要是 31 项原生 Provider/云身份和特殊平台适配、全目录联合验收、真实 Provider/embedding/MCP/OAuth/Gist/搜索联调、Docker 出网、macOS/Linux 与 Windows 权限场景，以及最终发布版本的干净安装/升级/恢复。在本机没有发现预配置的测试服务配置或已检查的常用测试凭据环境变量；Docker 命令不可用，WSL 未安装，且没有其他操作系统主机证据。本次没有安装系统容器组件或向真实账号发布内容。

结合本轮依赖解析、三项 Provider、完整本地基线及并发修复，正式发布仍暂估剩余 **12%–22%、7–12 开发人日**（环境齐备，不含等待时间）。尚无证据把上限降到 10% 以内。此估算不按测试数、API 数、目录条目数或勾选数量换算，也不把未完成范围移到 V2。

## Windows 高位退出码补充

I11f：后续 SDK 安装中断时发现进程守卫把 Windows 的无符号 DWORD 退出码直接交给只接受有符号 C int 的 os._exit，抛出 OverflowError 后又进入持有 stdin 锁的 daemon 线程收尾，命令可能拖到超时。三个真实子进程的 -1、最小 32 位整数及 Ctrl-C 状态均先复现失败；修复仅在守卫退出边界转换高位值，父进程仍读回相同 32 位 Windows 状态。新增测试和现有启动门槛、退出/输出、超时/取消、进程树测试共 11 项通过；不重复整个服务套件，其他平台路径未改。实现入口：[进程守卫](../../../../CoreService/src/modules/capabilities/processes/internal/integrations/process_guard.py)，[真实退出码测试](../../../../CoreService/tests/integrations/test_windows_exit_codes.py)。API、数据库与权限不变。


## 2026-09-15：AlephantAI 与发布收尾

2026-09-15 I07m3u：AlephantAI 原生 SDK、42 包 Windows 完整锁已安装；15 项原生/HTTP 场景和 22 项目录/契约回归通过。目录 62 available / 21 pending、49 SDK、65 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

继续执行 RLS01–RLS04；完整发布验收尚未完成，当前不更新为可发布。实际账号、容器与平台项目见[用户验收](user-acceptance.md)。本阶段只运行受影响测试，最终全量按固定清单分组执行。


## 2026-09-15：KServe 与 Parallel 原生接入

2026-09-15 I07m3v：KServe 与 Parallel 原生接入。30 项原生/HTTP、32 项参数/来源/版本和 22 项目录契约回归通过。 目录 64 available / 19 pending、51 SDK、67 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

复用固定原生请求构造与受控 OpenAI SSE 解析，完整保留图片、工具、公开 reasoning、原始用量和 Parallel 来源信息。KServe 固定 openai_chat 并使用根下 /v1，不自动探测或回落张量协议；Parallel 端点可能忽略参数，不承诺服务端硬上限。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 19 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[KServe 与 Parallel 原生接入](../../history/providers/kserve-parallel-sdk.md)。


## 2026-09-15：PredictionGuard 原生参数与完整流式接入

2026-09-15 I07m3w：PredictionGuard 原生参数与完整流式接入。32 项原生/HTTP/参数/用量/版本场景和 24 项目录与共享适配回归通过。 目录 65 available / 18 pending、52 SDK、68 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

保留 ChatPredictionGuard 原生模型类与参数构造，复用受控 OpenAI 兼容传输补齐上游图片、工具和用量缺口。输出上限映射 max_completion_tokens，禁止构造时探测和 SDK 图片下载，官方 /models 可读；未新增 API 字段。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 18 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[PredictionGuard 原生参数与完整流式接入](../../history/providers/predictionguard-sdk.md)。


## 2026-09-15：Xinference 远端原生客户端接入

2026-09-15 I07m3x：Xinference 远端原生客户端接入。31 项原生/HTTP/参数/版本场景和 22 项目录契约回归通过。 目录 66 available / 17 pending、53 SDK、69 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用固定 xinference-client 原生 Chat handle 与 SSE 解码，明确 model UID、服务根和受控 HTTP，不构造集群发现客户端。49 包锁只安装客户端，不安装服务器/权重。复现并修复未读错误响应覆盖 HTTP 分类，7 项错误边界单独复验通过。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 17 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Xinference 远端原生客户端接入](../../history/providers/xinference-sdk.md)。


## 2026-09-16：Diffbot RAG Chat 原生接入

2026-09-16 I07m3y：Diffbot RAG Chat 原生接入。31 项原生/HTTP/参数/用量/版本场景和 22 项目录契约回归通过。 目录 67 available / 16 pending、54 SDK、70 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

保留 ChatDiffbot 与固定原生 RAG payload 构造，受控兼容客户端补齐模型选择、结构化消息和完整流投影。默认根来自已安装 diffbot-python 常量，不开启知识图谱/抓取管理 API。实际模型能力与端点支持仍须在线核实。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 16 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Diffbot RAG Chat 原生接入](../../history/providers/diffbot-sdk.md)。


## 2026-09-16：SeekrFlow 原生请求与模型列表

2026-09-16 I07m3z：SeekrFlow 原生请求与模型列表。31 项原生/HTTP/参数/版本、5 项专用列表和 33 项模型发现/目录契约回归通过。 目录 68 available / 15 pending、55 SDK、71 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用固定 seekrai 的请求构造和 SSE 行解析，修正旧 LangChain 输入与工具/图片丢失路径。核心按原生契约发送原始 Authorization key；聊天 /inference/chat/completions，列表 /flow/pt-models，禁止管理写入。61 包锁已安装，实际账号能力仍需验收。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 15 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[SeekrFlow 原生请求与模型列表](../../history/providers/seekrflow-sdk.md)。


## 2026-09-16：安装器修复

2026-09-16 I27d：固定 pip 26.2.1，通过 --python 管理不含 pip 的独立环境，修复版本式 extras 的安装失败。37 项定向验证、真实本地 wheel 安装及实际 SDK 依赖解析通过；其余核心锁定包版本未改变。

见[固定安装工具链](../../history/providers/installer-toolchain.md)。未运行完整服务套件；剩余 15 项原生接入、最终联合回归和发布验证继续。


## 2026-09-16：Azure AI 当前原生类接入

2026-09-16 I07m3aa：Azure AI 当前原生类接入。35 项原生/HTTP/参数/版本/结构化流场景和 22 项目录契约回归通过。 目录 69 available / 14 pending、56 SDK、72 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

目录历史类名在固定发行包中映射到 AzureAIOpenAIApiChatModel；使用当前官方 OpenAI API 类、明确资源端点和受控客户端，不依赖已退役 Inference SDK。72 包锁已安装，普通和结构化流均保留原始用量；自动 Entra 获取/刷新与项目管理仍未接入。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 14 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Azure AI 当前原生类接入](../../history/providers/azure-ai-sdk.md)。


## 2026-09-16：Databricks 明确端点原生接入

2026-09-16 I07m3ab：Databricks 明确端点原生接入。33 项原生/HTTP/参数/版本/工作区隔离场景和 22 项目录契约回归通过。 目录 70 available / 13 pending、57 SDK、73 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。

使用 ChatDatabricks 的原生输入构造和受控 OpenAI 客户端，model 指定实际 serving endpoint，base_url 明确给出工作区 serving-endpoints 根。保留标准消息、公开 custom_outputs 和原始用量；不初始化默认 WorkspaceClient 或自动 OAuth/网关切换。155 包完整锁已安装。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 13 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Databricks 明确端点原生接入](../../history/providers/databricks-sdk.md)。


## 2026-09-16：Abso 明确双模型路由

2026-09-16 I07m3ac：Abso 明确双模型路由。24 项原生/HTTP/路由/用量/版本场景及 22 项目录契约回归通过。 目录 71 available / 12 pending、58 SDK、74 条目/协议组合；API rc.57 新增 AbsoOptions；151 操作/113 路径不变，306 Schema。

保留原生消息转换，接通明确 fast_model/slow_model、受控异步完整响应、图片/工具/思考/结构化输入和原始用量。40 包完整锁已安装；新增路由参与项目激活和运行冻结。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 12 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Abso 明确双模型路由](../../history/providers/abso-sdk.md)。


## 2026-09-16：Contextual 原生 Generate 接入

2026-09-16 I07m3ad：Contextual 原生 Generate 接入。18 项原生/HTTP/版本/自定义端点场景及 22 项目录契约回归通过。 目录 72 available / 11 pending、59 SDK、75 条目/协议组合；API rc.58 新增 contextual_generate；151 操作/113 路径/306 Schema 不变。

接通原生异步 Generate、系统指令/完整历史、完整响应及未知用量；41 包完整锁已安装。官方接口与用户声明的扩展能力分开说明，模型发现明确返回不支持。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 11 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Contextual 原生 Generate 接入](../../history/providers/contextual-sdk.md)。


## 2026-09-16：RunPod 原生队列端点接入

2026-09-16 I07m3ae：RunPod 原生队列端点接入。27 项原生/HTTP/版本/任务边界场景及 22 项目录契约回归通过。 目录 73 available / 10 pending、60 SDK、76 条目/协议组合；API rc.59 新增 runpod_jobs；151 操作/113 路径/306 Schema 不变。

接通原生输入构造、一次提交/同任务轮询、完整结果投影与核心取消；41 包完整锁已安装。未知用量不按字符估算，未确认远端取消记录诊断；真实 Worker 能力由用户配置。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 10 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[RunPod 原生队列端点接入](../../history/providers/runpod-sdk.md)。


## 2026-09-16：Kinetica 原生 SQLAssist 接入

2026-09-16 I07m3af：Kinetica 原生 SQLAssist 接入。11 项原生/HTTP/版本场景、14 项协议/错误回归及 22 项目录契约回归通过。 目录 74 available / 9 pending、61 SDK、77 条目/协议组合；API rc.60 新增 kinetica_sql；151 操作/113 路径/306 Schema 不变。

复用原生消息转换和双层 SQLAssist 响应封装，明确端点/Bearer 凭据；52 包完整锁已安装。不隐式读取数据库 context 或执行 SQL，未知用量不补零，扩展能力按实际服务器声明。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 9 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Kinetica 原生 SQLAssist 接入](../../history/providers/kinetica-sdk.md)。


## 2026-09-16：Vertex Gemini/Anthropic 明确云目标接入

2026-09-16 I07m3ag：Vertex Gemini/Anthropic 明确云目标接入。22 项原生场景、19 项 HTTP/协议/错误/版本回归及 22 项目录契约回归通过。 目录 76 available / 7 pending、63 SDK、79 条目/协议组合；API rc.61 新增 VertexOptions 和两个协议；151 操作/113 路径不变，307 Schema。

接通两个原生入口、项目/区域/API 版本冻结与受控 Bearer、思考签名/公开思考/实际用量；两份 72 包完整锁已安装。Gemini 不删除思考签名，Anthropic 使用原生标准块转换；自动 ADC 和管理目录仍独立待办。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 7 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Vertex Gemini/Anthropic 明确云目标接入](../../history/providers/vertex-sdk.md)。


## 2026-09-16：Bedrock 原生 Converse 接入

2026-09-16 I07m3ah：Bedrock 原生 Converse 接入。17 项原生/错误场景、5 项 HTTP/协议/版本回归及 22 项目录契约回归通过。 目录 77 available / 6 pending、64 SDK、80 条目/协议组合；API rc.62 新增 BedrockOptions 和协议；151 操作/113 路径不变，308 Schema。

接通原生 Converse 消息/Schema 与 Boto 二进制事件流，受控 API Key、明确区域、ARN/基础模型提示；46 包完整锁已安装。不隐式创建管理客户端，不按未知模型名降级为非流式，自动 AWS 身份仍独立待办。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 6 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Bedrock 原生 Converse 接入](../../history/providers/bedrock-sdk.md)。


## I27e：受控源码构建

2026-09-16 I27e：显式 SDK 源码构建已完成。锁 1.1 明确 source_builds/build_requirements，来源和构建工具使用完整哈希；旧 1.0 行为/引用不变。43 项不同定向验证通过，64 个旧 SDK 引用保持有效；三个 IBM COS 2.14.3 源码包已实际构建，Watsonx 的 54 个运行依赖通过 pip check 和原生导入。目录仍为 77 available / 6 pending；HTTP API rc.62、151/113/308 不变。Watsonx 推理与最终发布验收继续实施。

详见[源码构建](../../history/core-service/features/source-builds.md)。该阶段没有运行完整测试套件，开发范围为安装/解析模块；最终统一回归仍由 RLS02 承接。


## 2026-09-16：Watsonx 原生接入与 IAM 认证

2026-09-16 I07m3ai：Watsonx 原生接入与 IAM 认证。14 项原生/错误/分页场景、8 项 IAM 场景、10 项配置/API 场景及 22 项目录契约回归通过。 目录 78 available / 5 pending、65 SDK、81 条目/协议组合；API rc.63 新增 WatsonxOptions 和协议；151 操作/113 路径不变，309 Schema。

接通基础模型和部署端点，原生消息/工具、图片、思考强度及 SSE；核心服务换取并缓存短期 IAM token，凭据变更重新校验。54 个运行依赖与独立构建工具锁已安装，基础模型目录按明确操作发现，部署 ID 手动配置。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 5 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Watsonx 原生接入与 IAM 认证](../../history/providers/watsonx-sdk.md)。


## 2026-09-16：OCI 原生推理与独立签名

2026-09-16 I07m3aj：OCI 原生推理与独立签名。18 项原生/签名/错误/Schema 场景、8 项配置/API 场景及 22 项目录契约回归通过。 目录 80 available / 3 pending、67 SDK、83 条目/协议组合；API rc.64 新增 OCIOptions 和两种协议；151 操作/113 路径不变，310 Schema。

两个 OCI 条目复用原生消息、工具和 Schema 转换；独立认证进程使用官方 Signer 签署原始请求字节，支持 JSON API Key、安全令牌及显式配置文件。两份 67 包依赖锁已安装，推理 worker 不接收私钥，不隐式加载 ADS 或管理目录。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 3 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[OCI 原生推理与独立签名](../../history/providers/oci-sdk.md)。


## 2026-09-16：Apple 本机模型与外部工具执行桥接

2026-09-16 I07m3ak：Apple 本机模型与外部工具执行桥接。9 项适配层场景、5 项配置/平台场景及 22 项目录契约回归通过；Mac 原生运行待用户实机验收。 目录 81 available / 2 pending、68 SDK、84 条目/协议组合；API rc.65 新增本机协议与 URI；151 操作/113 路径/310 Schema 不变。

接通本机 system 模型；完整历史显式编码，工具选择使用受限 JSON，工具执行留在核心。35 包 macOS arm64 哈希锁已解析，当前 Windows 未安装或运行 Apple 原生框架，不能写成实机通过。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 2 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Apple 本机模型与外部工具执行桥接](../../history/providers/apple-sdk.md)。


## 2026-09-16：Kalibr 与 SpendGuard 包装型 Provider

2026-09-16 I07m3al：Kalibr 与 SpendGuard 包装型 Provider。5 项 Kalibr 原生场景、4 项已安装 SpendGuard SDK/Sidecar 方法替身场景、5 项冻结解析场景、3 项 HTTP 场景及 22 项目录契约回归通过。 目录 83 available / 0 pending、70 SDK、86 条目/协议组合；API rc.66 新增包装选项和两种协议；151 操作/113 路径不变，312 Schema。

补齐两种包装型接入，底层模型从已配置引用冻结，逐次独立授权，原始图片/工具/强度/用量通过核心原生模型传递；活动 Job/Run 与当前配置均保护叶子 Provider 引用。禁止路由方扩展目标或工具，Sidecar 变更决策不会绕过核心权限。两份 59/46 包锁已安装。

本批仅运行受影响测试；继续执行 RLS01–RLS04，尚有 0 项接入及完整发布验证未完成，不能将人工验收文档当作剩余代码已完成。见[Kalibr 与 SpendGuard 包装型 Provider](../../history/providers/model-wrappers.md)。


## 2026-09-16：原生云身份

2026-09-16 I07m3am：原生云身份获取与刷新完成；50 项针对性验证通过。API rc.67，151 操作/113 路径/313 Schema；83 项目录接入不变。真实账号与托管环境验收交由用户执行，最终完整回归和发布包检查继续。

见[实现与身份模式](../../history/providers/cloud-identity.md)。


## 2026-09-16：候选包与验收交接

2026-09-16 RLS03/RLS04：准备 0.1.0rc1 候选版；Windows 全新环境安装 123 个发行包且依赖检查通过，69 个 SDK 环境依赖检查通过。留存 0.1.0.dev0 wheel 创建真实工作区/会话/Store 记忆后升级，完成 HTTP、重启及 backup/validate/restore/activate 演练。源码包可独立重建 wheel，核对 630 项源码/数据/原生资产和 70 份 SDK 锁。新增 UA01–UA13 手册、83 项真实 Provider 矩阵及第三方来源记录。完整固定清单回归仍在执行；用户实机/账号验收未标通过。
