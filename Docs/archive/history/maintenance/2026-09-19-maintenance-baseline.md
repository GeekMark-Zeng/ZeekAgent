---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# ZeekAgent 维护基线（2026-09-19 历史记录）

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

当前结构见[项目结构](../../../overview/project-structure.md)。下文按盘点日期保留，不作为当前权限、模式或存储行为说明。

[完整历史提交与 BUG 修复索引](2026-09-19-commit-index.md) · [CoreService 文档](../../legacy-documentation-home.md) · [StudioClient 文档](../../guides/development.md)

盘点日期：2026-09-19。当前分支 `main`，源码 HEAD `a8fd172`。本文件承接在同一会话维护客户端和服务端的工作方式，记录现状、历史与分离约束；不替代各端的正式契约和实施记录。

## 1. 信息来源与覆盖范围

已通过 `read_thread` 逐页读取两个关联会话，直到 `hasMore=false`：

| 会话 | 分页 / 轮次 | 有正文 / 空轮次 |
|---|---|---|
| 设计 CoreService 架构文档（01a071de-48a4-74f3-b0cd-fd57aaee3fd6） | 8 / 77 | 27 / 50 |
| 设计 CoreService 客户端原型（01a090f7-0edc-7411-9476-9171d1f7cc5a） | 5 / 46 | 25 / 21 |

空轮次没有返回具体对话，不能声称其内容已读。使用两端 README、需求与架构、功能实施、兼容性、进度、测试、发布和运行诊断记录，以及当前源码与 Git 历史交叉补足。仓库含 132 份 CoreService/docs Markdown、23 份 StudioClient/docs Markdown，另有两端 README 和客户端 AGENTS。

[历史索引](2026-09-19-commit-index.md)保留当前 HEAD 可达的全部 262 个提交，其中 49 条标题显式为 `fix`；这不是 BUG 总数。功能、适配、发布和样式提交也可能包含修复。未留存的现场、未提交内容和空轮次无法由提交标题推断。

判断当前行为时，依次核对当前源码/公开契约、最新能力和兼容性记录、对应实施与测试证据，再参考早期设计或历史会话。文档之间不一致时明确记录差异，不默默把旧描述当成当前限制。

## 2. 当前项目与版本

| 项目 | 当前基线 | 主要职责 |
|---|---|---|
| CoreService | Python 3.12；FastAPI；LangGraph/LangChain；包版本 0.1.0rc2 | 独立本机单用户 Agent 服务，HTTP/SSE、业务执行、持久化与恢复 |
| StudioClient | Tauri 2 + Rust；React 19 + TypeScript + Vite；版本 0.1.0 | 桌面交互、展示与状态投影、原生传输、可选内置服务生命周期 |
| 公共契约 | 1.0.0-rc.70；154 操作、114 路径、316 设计 Schema | 服务端 OpenAPI 与客户端生成 manifest 的版本、计数和源文件 SHA-256 本次核对一致 |
| 发布边界 | 当前源码已超过原始 rc2 候选包基线 | 旧 rc2 分发包仍是历史产物；客户端记录已重建 rc.70 Sidecar，不能仅凭包版本判断内容 |

CoreService 主要模块为 `api`、`domain`、`application`、`configuration`、`runtime`、`persistence`、`integrations` 和内置资源。单 worker、数据目录实例锁、SQLite WAL、业务事务和原生 LangGraph Saver/Store 协同工作；客户端断连不会自动取消独立服务中的已接受任务。

服务已有能力包括：

- 多工作区、会话树、历史搜索、首条消息创建、分叉、归档及删除。
- Build/Plan、五种内置子 Agent、自定义 Agent、意图/规划/执行/验证、有界修复和持久运行队列。
- 五类声明式工作流节点、调试与原生检查点恢复；审批、提问、引导、取消及显式重试。
- 25 个固定名称工具，文件/二进制/搜索/Git/Shell/Web、隔离工作副本、快照、变更审核与合入。
- 83 项 Provider 目录接入，独立模型能力与参数、SDK 隔离环境、云身份及流式/结构化输出适配。
- MCP、Skill、Plugin、长期记忆、相关记忆注入、压缩、pin/clear 和上下文来源审计。
- 附件、导出/分享、工作区资料迁移、后台 Job、未知副作用核对、备份恢复。
- 七角色开发规范、五个内置开发 Skill、项目简报、输入 token 分项诊断和六题编码评测工具。

StudioClient 主要模块为 `src/contracts`、`bridge`、`state`、`features`，以及 Rust `transport`、`commands`、`sidecar`。已交付会话、可停靠面板、工作流画布、上下文/变更/活动/恢复、资源和模型设置、深浅主题、中英文、独立界面/代码字体、流式 Markdown 与语法高亮。任务记录覆盖 S01–S46；操作目录覆盖不等于所有业务场景均已真实验收。

明确保留的范围：不引入 Deep Agents；V1 不实现任意 Python/JS 工作流代码节点、PTY、跨设备云同步/市场等已归入后续的能力。真实 Provider 账号、Apple、部分容器/符号链接/跨平台及模型效果验收按各自记录判断，不以替身或接口数量替代。

## 3. 当前关键运行语义

1. `POST /api/v1/sessions` 必须携带首条 input，一次接受 Session、Turn、Run 与标题 Job；旧空会话/自填 title 创建已废除。客户端不能再次发送同一首条消息。
2. rc.69 起立即返回 Run、临时标题和 title_job_id。标题 Job 等首轮结束或让出人工处理后执行，不抢占首轮；标题失败不影响对话，后台结果不能覆盖用户改名。
3. 工作区会话必须等托管工作副本 ready。准备失败时读 WorkingCopy/Job 诊断，显式恢复；不能回退到直接改原目录。
4. Run SSE、服务/会话 SSE、快照与历史各有用途。Run 终止后仍需观察标题 Job；过期游标重取一致快照，不能拼接不同快照的分页。
5. 创建和需要幂等的操作保留稳定请求身份；PATCH/DELETE 遵守最新 ETag/If-Match。未知结果保留原键和正文，不能换键自动重试制造重复副作用。
6. 归档阻止新任务但不等于取消已接受任务。工作区删除级联逻辑删除所属会话；单独删除会话接受后台清理 Job，保留共享分叉引用和原项目目录。202 仅代表接受，204 工作区删除与 Job 完成不能混淆。
7. 模型、模式和上下文在 Run 接受时冻结；权限收紧仍在派发边界复核。客户端展示或选择不能自行提升权限或伪造模型能力。
8. 内置模式关闭 Studio 会停止其拥有的服务；外部模式不认领或停止外部服务。需要关客户端后继续执行时使用独立服务。

精确定义见[首条消息](../../../implementation/core-service/session-start.md)、[生命周期](../core-service/features/resource-lifecycle.md)、[API 迁移](../../reference/api/breaking-changes.md)及[客户端架构](../../design/architecture/studio-client.md)。

## 4. 历史修复的主要脉络

以下是问题域索引，不把每行视为单个 BUG，也不替代完整历史。

| 问题域 | 已记录的修复与必须保留的行为 | 代表提交 / 记录 |
|---|---|---|
| 计时与排队 | 时钟变化不扰乱运行预算和队列；引导顺序及图片 detail 保留 | 61b21df、a3bfb46 |
| 中断与进程恢复 | 核对已发生效果、恢复未派发命令和进程回执；不让阻塞续跑占住其他执行 | 98738c1、222baf6、ecd5677 |
| 权限与 Agent | Plan 禁止可写专家；删除前读取后代指令；运行中实时上限及 MCP 容器冻结权限 | bd3bc83、f828715、72dec68、a164439 |
| 审批、MCP 与工作流 | Job 保留审批引用；原生 interrupt 恢复提问；保留工作流根结果；编译前限制展开规模 | 17f1118、c9270da、c468244、d9973e1、6e1164a |
| 历史、分叉与上下文 | 精确继承产物授权；模型变化不丢来源；历史图片以来源参与摘要；MCP 结果进入 pin/replay | 1839d90、2d28f5b、b69925d、db12293 |
| 副作用与文件证据 | 核对身份与回执后才提交成功；验证 apply/进程/文件/外部文件证据和缺失快照边界 | 04f0de8、df7925b、1d7518f、b9a9856 |
| 持久化与原生执行 | 保存工具参数流、收尾中断边界、业务写入排队、Windows 高位退出码 | ff881c4、ea95ab9、7c39107 |
| API 与模型接入 | 调用字段、传输元数据与 MCP 作用域一致；Provider 能力、原生协议、用量和 SDK 依赖逐批校正 | 24f4acb、2615b1b、6157509；CoreService 各 SDK 专项记录 |
| 编码增强与发布验证 | 无效评测成功标记/空报告、缺文件副本派发和特殊文件读取边界补测修复 | 2951af9 及 rc2 发布记录；不只检索 fix |
| 首条消息与标题 | 两步创建先改为原子首发；同步标题阻塞随后改为后台 Job；客户端持续跟踪并保护手动改名 | 252bf8b、95c90b5、0ea79ac、3ee5a73 |
| “没有响应”与失败反馈 | 副本准备失败显示诊断/恢复；明确创建拒绝解除输入锁；后续 Run 失败展示原因及 Attempts | 28c1b34、cddea15、a697530 |
| 生命周期 | 服务归档/删除与清理；客户端有版本确认、409 阻塞展示、失效缓存清除及分页 410 恢复 | e805cef、233ec5c |
| Provider 客户端 | API Key 创建、真实 SDK 引用/安装、能力和协议契约升级；失败不伪造已安装或成功 | 21e7e51、cde6732、1ed3d82、78a152b |
| 桌面与构建 | 内置服务管道/进程树/退出；CSP 校验器；换行摘要稳定；最终 Cargo 资源副本不残留旧服务 | 3c24c16、0425c94；StudioClient M01/M02 |
| 布局与工作流 | 页面不越出视口；拖动保留节点测量/连线；画布高度、节点改名和引用、属性栏及 JSON 编辑 | 873249c、1a4dda9、ef32fd2、d2a0b3a、f670ac5 |
| 菜单与视觉 | 遮挡/裁切/点击关闭/键盘导航；图标区分；工作区分组与间距；品牌进程图标更新 | d769eae、95f535c、b1a6cdc、0e13594、c85673c、7b837ad |
| 输入与流式性能 | 输入框按内容扩高及光标可见；增量通知合并、Markdown/高亮复用、工具详情延迟展开、局部错误恢复 | 7ecad8c、a8fd172 |

## 5. 仍须保留的故障与证据边界

- **首条无回复的原现场并未全部复现。** 服务端确认并修复同步标题阻塞；客户端另一次现场发现副本 Job 失败且目录不存在，旧任务当时未恢复。不能把这些不同现场合并成一个已彻底解决的根因。
- **S44 第二轮实际已发送并失败。** 冻结模型的 tool_calling/structured_output 均为 false，意图阶段需要其一。客户端补齐失败可见性，没有擅自更改用户模型能力。
- **S46 验证阶段的模型输出问题仍有服务侧诊断缺口。** 检查点记录 StructuredOutputValidationError，公开 API 仅有泛化的 Graph execution failed；客户端不能从普通 API 恢复内部错误详情。后续应由服务通过经过筛选的公开诊断解决，而不是让客户端读取数据库/检查点。
- **trusted_local + workspace_full 的 run_shell 拒绝是权限边界。** 不能把换 Shell 或客户端重试当修复，也不能为显示“成功”放宽权限。
- **原生设置错误页尚未复现。** 浏览器压力测试和已修复的高频渲染问题，不证明所有原生 Windows 最大化/还原问题已消失。
- 以上现场证据与限制见[运行界面诊断](../../verification/studio-client/runtime-ui-diagnostics.md)、[客户端进度](../studio-client/implementation.md)和[服务首轮检查](../../../implementation/core-service/session-start.md)。本次未启动用户服务、读取用户数据库或恢复历史任务。

## 6. 前后端分离：已有边界与剩余依赖

主体业务数据流：

```mermaid
flowchart LR
  UI["React：交互与展示"] -->|"Tauri IPC Channel"| RUST["Rust：HTTP / SSE / 文件传输"]
  RUST -->|"版本化公开契约"| CORE["CoreService：执行与业务状态"]
  CORE --> STORE["服务持有数据库 / 检查点 / 凭据 / 工作副本"]
  OTHER["其他独立客户端"] -->|"同一公开契约"| CORE
```

当前检查没有发现 CoreService 源码依赖 StudioClient，也没有发现 React 直接使用 fetch/EventSource 等连接核心服务。业务层分离已有基础，**但当前仍存在构建和 Sidecar 实现依赖，尚不能宣称完全无耦合或两端可脱离彼此源码独立构建。**

| 现存依赖 | 源码依据 | 后续分离目标 |
|---|---|---|
| 契约/文档生成硬编码同仓库路径 | StudioClient/scripts/generate-contracts.mjs | 消费明确版本的公开契约分发文件；来源路径可配置，文档索引不成为业务构建前提 |
| Provider 支持数据读取服务源码和内部锁目录 | StudioClient/scripts/generate-provider-support.mjs | 使用公开能力接口或独立版本化能力清单；客户端不解析服务内部目录约定 |
| 桌面默认构建依赖服务源码、uv.lock 和本机工具 | StudioClient/scripts/prepare-sidecar.mjs；src-tauri/tauri.conf.json | 服务单独构建可分发产物，桌面装配已验证版本；保留可选同仓开发便利 |
| Python 启动包装导入 create_app/AppSettings | StudioClient/sidecar/studio_core.py | 由服务拥有稳定启动/就绪/停止入口，客户端只管理其拥有的进程 |
| SDK 安装包装导入 SDKEnvironments/SDKRuntimePlan/domain | StudioClient/sidecar/studio_provider_runtime.py | 使用服务公开 CLI/API 或服务发布的管理入口，避免客户端绑定内部类与存储布局 |
| 客户端本机检查服务工作区 root_path | StudioClient/src-tauri/src/workspace_directories.rs | 仅适用于当前同机模式；如扩展远端，应由服务返回目录可用性 |
| 外部连接限制为回环 HTTP(S) | StudioClient/src-tauri/src/transport/contract.rs；CoreService 本机访问限制 | 当前支持同机独立服务。跨机器部署需要独立确定认证、传输和文件访问契约，不等于去掉回环校验 |

这些是现状盘点和后续目标，本次没有实施解耦重构，也没有放开网络访问。

此后统一维护必须遵守：

1. **CoreService 独立运行，不依赖 Tauri、React、客户端状态或客户端目录。** 服务自己决定执行、权限、恢复和数据生命周期。
2. **StudioClient 通过版本化公开接口操作业务。** 不直读写服务数据库、业务配置、内部 Python 类或检查点来实现功能/绕过接口；现有管理包装作为待消除依赖记录，不继续扩散。
3. **共享内容限于公开契约及分发元数据。** 不抽取横跨两端的私有业务模块；服务内部重构不应强迫 UI 同步修改。
4. **Sidecar 是可选部署组合。** 同包分发不改变接口边界；外部服务模式应可独立使用，关闭/切换客户端不接管外部进程。
5. **跨端变更先明确契约。** 服务实现真实语义，客户端消费契约及可观察状态；缺少能力时扩展通用服务 API，不在 UI 伪造成功。
6. **分别验证并联合核对。** 各端有独立测试/构建入口，跨端测试通过公开接口和明确版本的服务产物；最终独立交付不能依赖另一端源码恰好在旁边。

## 7. 文档漂移与后续记录方式

本次发现但未改写原历史材料：

- Docs/README.md 部分 API 索引摘要仍为 rc.69 或 151 操作/113 路径/302 模型，当前契约为 rc.70/154/114/316。
- current-capabilities.md 的工作区/会话表已经有删除，但随后仍有“没有永久删除会话或删除工作区操作”的旧句；全部 API 章节标题仍为 151。
- architecture-design.md 页首保留设计阶段“待确认/尚未实现”，与现在实现进度不同。
- 某些验收说明保留旧计数；旧发布 rc2 的 rc.67 数据是其产物的真实历史，不能统一替换为 rc.70。
- 客户端架构中的“当前 rc.69”局部标题对应首发功能演变，后文已追加 rc.70；以当前生成契约和后续记录为准。

后续每个修复记录：症状与触发条件 → 根因及所属层 → 修复行为 → 契约/兼容性影响 → 回归测试与环境 → 提交。历史结论被新行为覆盖时追加解释，不删除证据。

用户现已统一授权在本会话处理两端的后续修复升级；旧会话“本轮只改客户端/服务端”的临时范围不能成为新的跨端修复障碍。具体需求内的改动仍各归各端，不因会话合并而合并职责。

继续遵守当前分支规则：未经明确授权不创建/切换分支或通过 worktree 间接切换。源码及注释英文，中文仅用于文档或按现有规则编码的翻译资源，单个非 Markdown 代码文件不超过 1,500 行。测试按复现和最小受影响范围执行；客户端已确认的视觉和交互标准继续保留。

## 8. 本次验证

本次仅新增统一维护文档和历史索引；没有修改产品代码、配置、数据库、构建产物或 Git 分支，也没有重新执行历史测试。

只读核对：Git 当前状态与完整提交索引；两端公开契约版本/计数/源文件摘要；关键跨端引用与传输/Sidecar 源码；新增文档链接和差异空白检查。历史测试结果均属于原记录，不计为本次通过。
