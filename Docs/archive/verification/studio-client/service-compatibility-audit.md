---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# CoreService 兼容性与能力接入核对

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

核对日期：2026-09-19。来源：[破坏性变更](../../reference/api/breaking-changes.md)、[当前能力](../../overview/current-capabilities.md)、设计 OpenAPI、后端配置校验和当前客户端源码。仅修改 StudioClient，没有修改 CoreService。

## 当前补充：rc.71 意图预算与诊断（S48）

契约仍为154操作/114路径/316模型；仅将省略配置时的意图输出默认值从512同步为4096。已有字段、显式上限和冻结Run不变；客户端只更新生成契约、源文档摘要和内置服务，不判断模型预算或调用服务私有实现。新失败原因及阶段详情通过既有公共Run/Attempt接口显示。

同时补齐明确Plan模式的确定性意图分支：服务以intent阶段skipped并携带intent=plan表示无需调用分类模型；计划完成且Run成功后，同样显示Build入口。缺少明确Plan决策、旧代次或活动运行仍不能触发交接。

## rc.70 资源生命周期（S40、S42）

核对服务端提交 `e805cef`、breaking-changes、current-capabilities 及 resource-lifecycle：**154 操作／114 路径／316 Schema**，129 份来源文档。没有删除既有 API；新增两个 DELETE 和生命周期字段。客户端未修改服务端，Provider／SDK 接入能力保持原样。

| 变化 | 客户端适配 |
|---|---|
| Workspace.archived／deleted_at，列表 archived／deleted | 管理视图支持归档／恢复、已删除记录；侧栏分组，已归档工作区可查历史、不可发起新任务 |
| WorkspacePatch.name 变为可选且至少一个字段 | 更新类型与校验器；归档只提交 archived，不强塞 name 或空值 |
| DELETE Workspace → 204 | 专用确认明确级联逻辑删除会话、保留原目录；无 JSON 正文，空响应按成功处理 |
| DELETE Session → 202 session_delete Job | 专用确认、Job 进度、保留共享消息及清理计数、显式失败恢复；202 不当作物理清理完成 |
| 两个 DELETE 的必需头 | 使用最新版本 If-Match 和稳定 requestId／Idempotency-Key；未知结果重试保留原请求，明确拒绝后刷新再确认 |
| 删除依赖和重复清理 | 显示 blocking_resources；已有 job_id 查询原任务，不自动取消活动依赖或新建替代清理 |
| 普通访问隐藏已删除资源 | 删除后清理本地缓存；404／410 不继续呈现旧会话，可在 deleted=true 维护列表取得元数据 |
| 删除使分页快照失效 | 普通列表和 Run 快照有界重新列举，丢弃旧页，避免混合过期数据 |
| 旧创建等幂等回执 410 | 不自动重放或换键；首轮草稿提示显式新会话，避免复活已删除会话 |
| 数据库迁移与降级 | 随包更新服务及 0034 迁移；升级自动备份由 CoreService 执行，旧二进制不能直接打开新库 |

61 项相关前端测试、5 项生成／契约测试、真实 Rust→CoreService 临时项目生命周期联调及桌面构建通过。最终随包解释器读取到两个 DELETE 和新增模型，28 个变更服务模块与源码字节一致。验证未删除用户真实工作区或会话；详细边界见 testing.md。

## rc.69 首轮优先与异步标题的既有适配（S37）

核对服务端提交 `0ea79ac`：**152 操作／114 路径／315 Schema**，关联文档 128 份。Provider／SDK 目录未变。本次没有修改 CoreService，也不保留旧的空会话创建方式。

| 服务端变化 | 客户端处理 |
|---|---|
| 201 立即接受，title 为临时摘要 | 立即接入 run.run_id，不额外等待标题；等待文案改为开始对话 |
| 可选 title_job_id | 登记后台 Job，严格模型同步；不要求旧 rc.68 接受回执存在此字段 |
| 新 getSessionTitleJob | 打开会话后发现任务；重启／丢失回执仍可恢复状态和用量；历史 404 不报错、不反复观察 |
| 标题可晚于 run.finished | 独立 Job 查询及 1.5 秒轮询，不受 Run 结束或 Context 标签隐藏影响；沿用服务级 SSE 刷新会话列表 |
| 最终用量位于 Job.result.usage | Context 显示真实结果，null 不转零、与 Run 分离；旧回执同步用量继续按旧语义显示 |
| failed／recovery_required | 显示标题任务错误，对话不受影响；原 JobMonitor 显式恢复，不重发首条消息 |
| 用户改名和 applied=false | 读取实际 Session，绝不将 Job.result.title 当作一定已发布；保留用户标题 |
| 原幂等回执可包含过时标题 | 不覆盖更新版本的 Session 缓存，接受／重放后强制读取当前 Session |
| session_title Job/result 类型 | 生成 TypeScript、Rust 操作目录及 Schema，新增唯一菜单图标和 JobMonitor 入口 |

50 项前端定向、5 项生成／契约检查和真实 Rust／CoreService 会话联调通过。真实服务验证首轮输出后标题完成、任务找回／最终用量、同键原始回执和最新 Session 的区别；本机模型协议替身不代表外部标题质量。Sidecar 按当前源码重建，详细证据见测试说明 S37。

## rc.68 首条消息创建的既有适配（S35）

本次只跟进服务端提交 `252bf8b` 及验收提交 `86f56ce`。契约为 **151 操作／113 路径／314 Schema**，关联文档 **128** 份。API 参考开头仍写 313 个模型，其 current-capabilities 和机器规范均为 314；客户端按机器规范生成，没有改动服务文档。

| 破坏性变化 | 客户端适配 |
|---|---|
| createSession 删除，无兼容别名 | TypeScript、Rust 操作表、验证器、菜单与联调脚本均改为 createSessionFromMessage；移除旧类型／校验器 |
| input 必填、title 禁止 | 主输入框及高级表单提交完整首条 UserInput；删除本地截取标题算法，保留工作区、执行方式、Agent、模型选择 |
| 响应改为 SessionStarted | 从 session 读取标题、ID 和版本，从 run.run_id 接入现有流；不再重复调用 createTurn |
| 模型生成标题 | 显示等待状态，失败保留草稿和原请求标识，不创建占位会话、不本地降级命名 |
| 首条图片 | 上传不传 session_id，再引用 artifact ID；保留图片 detail、附件和 Agent mentions，模型能力错误原样展示 |
| 60 秒生成上限 | 新创建专用 Rust HTTP Client 的读取／总超时为 90 秒，其他 HTTP 和 SSE 保持原设置；先复现 60 秒提前中断再修复 |
| title_usage 独立且可未知 | Context 独立展示原始回执，不合并 Run 账单，null 保持未知；只在当前连接内保留，断开清除 |
| 幂等与配置变化 | 冻结完整创建正文及 requestId，重试同键同输入；成功回执复用、409 显示真实原因；不承诺提交前远端计费恰好一次 |
| 旧发布包仍为 rc.67 | 重新按当前源码构建 Sidecar，不能只凭包版本 0.1.0rc2 判断契约；外部服务需同步更新源码／安装 |

现存会话 GET／PATCH、后续 turns、分叉和历史导入未改变。其余 Provider、SDK 目录和协议本批没有变化，现有接入继续保留。40 项首批定向回归加两项新增表单／用量测试通过，共 42 项；13 项 Rust 传输、5 项契约检查、4 项真实 CoreService 联调通过。模型为本机协议替身，不宣称外部标题质量或付费 Provider 实际验收。详细构建及产物验证见 [测试说明](../../history/studio-client/implementation.md) S35。

## rc2 编码增强的既有适配（S23）

本轮跟进 CoreService **0.1.0rc2**（CE01–CE06）。HTTP 设计契约仍为 **1.0.0-rc.67／151 操作／113 路径／313 Schema**，OpenAPI 文件摘要也未改变，没有失效路径或新增请求迁移。索引关联文档更新至 **127** 份。需要更新的是内置 Skill 操作、Context 展示及实际随包服务，不能只因 API 版本不变就继续分发 rc1。

| rc2 变化 | 客户端核对与适配 |
|---|---|
| 五个 builtin Skill | 列表本来按 ID 定位，不依赖空目录或首项。补上独立启禁按钮，GET 最新版本后只 PATCH enabled；只读定义继续禁止编辑／删除，并可按当前用户／工作区创建同名覆盖 |
| 更多操作中的 patchSkill | 原先预填完整 definition，会使只读 Skill 的启禁请求被 403 拒绝。现在只预填 enabled，锁定 definition；选中只读 Skill 时菜单不提供删除 |
| 模型输入分项 | 显示 system／conversation／tools／response_format 的本地估算；旧记录只有 message_tokens 时保留原含义，不用零值编造新分项 |
| 工具观察标志 | 分别说明未收到工具参数、观察到空的具名工具列表、旧记录未知；不把缺失观察等同于实际请求没有工具 |
| 项目简报 | 显示实际输入的执行模式、宿主／执行 OS、Shell／文件根，保留 block_digest、清单哈希与完整 snapshot；预算截减、权限／额度／可用性省略分别说明 |
| 未知诊断 | 所有原始字段继续保留在「全部诊断」中，不丢弃未来开放对象字段，不在查看 Context 时重新扫描项目 |
| 七角色开发规范 | 现有 Agent Markdown 详情自动显示 zeek.coding/1；客户端不覆盖系统提示、自定义定义或已冻结 Run |
| 执行版本 34 | 客户端没有硬编码旧内部版本，无需重写请求；更新 Sidecar。旧运行不强加项目简报，降级须使用升级前备份 |
| 六题编码评测 | 保留服务端 list/run/compare CLI 边界，没有新 HTTP API；真实模型效果评测由用户执行，不自动调用付费模型或将协议替身计为质量得分 |

本轮先复现只读 Skill 操作和新诊断缺失，再完成前端、真实 Rust／Sidecar 与随包资源验证；详细结果见 [测试说明](../../history/studio-client/implementation.md) S23。没有修改 CoreService 源码。

## rc.52 → rc.67 的既有适配（S22）

S22 已同步 Provider 的 18 种协议和 313 个 Schema；以下保留该次适配范围。当前内置目录修订仍为 `2026-09-16.15`。

没有发现已删除或改名的 API 调用。本次的主要不兼容是新协议枚举、Provider 的严格字段校验、SDK 安装范围，以及云身份路径和认证规则。内置目录当前修订为 `2026-09-16.15`，83 available／0 pending；界面仍读取实时目录，不把这些数量当固定契约。

| 检查项 | 发现与处理 |
|---|---|
| HTTP 操作、方法、路径和必需头 | 逐项比较原操作目录，唯一差异为 createMcpConnection 的权限说明；无删除、方法／路径或必需头变化。生成契约、Rust 映射、ETag／幂等头检查通过 |
| 协议枚举 | 5 扩至 18 种；重新生成 TypeScript、Schema、65 个 CSP 校验器，并补齐显示名称 |
| Provider 新字段 | 新增 11 个选项 Schema；创建、编辑和模型保存保留新字段并检查条件约束 |
| 云目标 | Azure 部署、Shroud、Cloudflare、Abso、Vertex、Bedrock、Watsonx、OCI、Kalibr、SpendGuard 配置均有入口 |
| 云身份 | 接入 9 种模式，按 Provider 限制选项；密钥型模式走凭据资源，CLI／ADC／profile／托管身份不保存 API Key |
| AzureChatOpenAI 身份 SDK | 原生接入本身不接受主 SDK 引用；单独安装 Azure 身份 SDK，保存到 cloud_identity.sdk_runtime_ref |
| SDK 白名单 | 原先只允许 8 种，现按随包目录和锁生成前后端一致的元数据：70 种 SDK，其中 69 种有 Windows x64 锁 |
| SDK 锁 1.1 | Sidecar 更新至新服务版本，安装入口复用 CoreService 的 source_builds／build_requirements 校验，返回 source_builds |
| 本机协议 URI | Apple 的 local://apple-foundation-models、SpendGuard 的 local://spendguard 不再被 HTML URL 输入拦截；后端契约仍约束远程端点 |
| OCI／云身份路径收紧 | 提交前拒绝普通相对路径；要求绝对路径或 ~/，路径属于 CoreService 所在主机，不按 Studio 工作目录猜测转换 |
| 模型 ID 与发现 | 部署／Publisher／ARN／OCI／system 模型给出提示；禁用后端明确不支持的发现入口，Watsonx 部署手动填写，Apple 保留本机发现 |
| 旧自定义配置 | 不自动转换为内置 SDK，不批量改地址、模型、凭据或冻结运行；旧三个自定义协议仍可保存 |
| 窗口与思考参数 | 继续使用 context_window_tokens、max_output_tokens、reasoning_effort；不恢复输入上限编辑 |
| 流式与完整响应 | 继续消费 SSE／最终消息，支持无 token 增量的完整响应，不伪造逐 token 流；工具、reasoning 和未知用量沿用原契约 |
| MCP 冻结权限 | 403 permission_denied 原样呈现，mutate 不自动重试或重复批准；修改当前权限不能放宽旧 Run 的冻结上限 |
| 即时记忆工具 | remember_memory 已属于 Build 的动态工具投影；不硬编码 25 个工具，不把 source_ids 假定为会话 ID；原记忆管理入口继续使用 |
| Windows 退出码 | 数字输出保留完整值，不做 32 位有符号截断 |

## 认证与配置迁移

1. 旧 OCI profile 配置若使用相对 config_file，请修改为原身份文件的绝对路径或 ~/ 路径。客户端不会猜测旧文件位置，也不会自动重写用户配置。
2. Azure CLI、托管身份、Google ADC、AWS profile 和 Databricks profile 在服务主机上解析身份。使用前应在那里完成登录或准备配置；Studio 不代替 CLI 发起登录。
3. Azure 客户端密钥、Google 服务账号 JSON、AWS key JSON、Databricks OAuth 客户端密钥保存为凭据资源。Provider 只保存引用，正文不进入 Provider 导出。
4. AzureChatOpenAI 的身份 SDK 引用单独保存；其他云 SDK 可复用主 SDK 环境。配置变更继续受 ETag 和项目激活规则约束，旧 Run 不被改写。
5. 新协议、配置和内部冻结版本不能直接交给旧核心恢复。升级无业务数据库迁移；降级须按服务端文档先结束相关活动任务并使用兼容备份，不能覆盖不可变 SDK 环境。

## 当前能力与客户端位置

以下对应当前能力文档 2.1–2.13。客户端入口、接口契约与外部账号验收是不同层次。

| 服务能力 | 客户端接入 | 边界 |
|---|---|---|
| 本机服务／配置／数据 | Sidecar、连接对话框、服务及工作区设置 | 数据库离线恢复仍按停服 CLI 流程 |
| 工作区／会话／历史 | 文件夹入口、搜索、归档、树、分叉、工作区删除与会话清理 | 使用 rc.70 正式接口；区分逻辑删除、202 清理接受和 Job 完成 |
| 调度／对话／子 Agent | 输入区、引导／排队、审批／问题、调用详情 | 模式权限由服务执行，模型选择影响新轮次 |
| SSE／观测／恢复 | Rust SSE、运行详情、可停靠输出、Job／Operation 结果 | 支持单块完成、快照恢复与未知效果审核 |
| 上下文／附件 | 上下文面板、固定／压缩、Rust 文件传输 | 不宣称服务端不存在的通用音视频／PDF 解析 |
| 长期记忆 | Memory 设置、资源库、提取／索引、工具内容块 | remember_memory 来源和权限由 CoreService 校验 |
| 副本／文件／变更 | 变更检查器、逐文件决策、显式应用 | Agent 工具负责文件操作，保留后台授权 |
| Git／Shell／容器／网络 | 运行详情、进程、Git Job、能力诊断 | Docker 镜像、Ollama／Xinference 服务和模型权重属于外部前置条件 |
| 权限／审批／未知效果 | 待处理决策、Grant、Operation／Job 监视 | 不放宽冻结权限，不自动重放未知副作用 |
| Agent／Skill／Plugin | 资源库、安装预览与执行 | Extension 注册元数据不等于任意第三方执行插件 |
| MCP／OAuth／凭据 | MCP 专用页、外部授权、凭据表单 | OAuth 回调由浏览器返回 CoreService；403 不自动重试 |
| 工作流与调试 | 自适应画布、YAML、版本、断点／单步／状态编辑 | 五类 V1 节点；没有 Python／JS 节点 |
| 导出／分享 | 冻结预览、Job 和产物下载 | 发布仍由用户明确触发 |
| 内置 Provider／SDK | 独立实时目录、创建／连接配置、模型、SDK 安装 | 账号、部署、原生平台和真实模型能力需目标环境验证 |

## 平台和运维边界

- Windows 客户端支持安装目录中有 Windows x64 锁的 69 种 SDK，按需安装，不预装全部依赖。平台信息从锁生成，不凭 available 状态假定可以安装。
- Apple 需要兼容的 Mac、系统模型和 macOS arm64 SDK；Windows 端显示平台限制，禁止误装。服务端也没有宣称 Mac 原生实机已验收。
- Watsonx 的 1.1 锁包含源码构建；安装工具和源码哈希由 CoreService 检查。本次不把计划检查当成所有依赖的实际安装。
- provider-runtime resolve、数据库恢复、镜像准备等 CLI 运维没有虚构 HTTP API。外部服务在其主机安装／解析锁，再将不可变引用填入 Studio。
- 模型目录没有完整能力声明；常用 9 项接入保留既有可编辑预设，其他接入要求显式模型或发现后配置。新增接入不靠猜测模型名来制造“一键可用”。

逐操作入口见 [接口映射](../../../reference/api/operations.md)，配置方法见 [内置 Provider](../../../guides/providers-and-models.md)，本次测试和桌面证据见 [测试说明](../../history/studio-client/implementation.md) S22。
