---
status: current
reviewed: 2026-10-19
---

# ZeekAgent 唯一执行体系：代码实现

本说明对应[唯一执行设计](../../design/architecture/agent-execution.md)。当前实现统一使用原 UltraBuild 的行为，不再提供 Build 或 Agent 模式切换。

## 主 Agent 与配置冻结

| 职责 | 源码入口 | 当前实现 |
|---|---|---|
| 内置主 Agent | `CoreService/src/builtin/agents.py` | `definitions()` 仅返回 `zeekagent`，保留协调、模块交付、验证、文件及工作流工具 |
| 唯一执行提示词 | `CoreService/src/builtin/execution_prompt.py` | 组合共享 Coding 指导和动态并行规则，不再拼接模式分支 |
| 共享职责指导 | `CoreService/src/builtin/coding_prompts.py` | 主 Agent、通用任务和验证提示词按职责组织 |
| 解析当前主 Agent | `CoreService/src/configuration/runtime.py` | 会话固定解析 `zeekagent`，保留同名声明解析和来源身份冻结 |
| 冻结运行输入 | `CoreService/src/domain/runs.py` | `RunConfiguration` 保留模型绑定、权限、工具、任务身份和快照，不再保存模式或模式交接上下文 |
| 新会话和运行接收 | `application/session_starts.py`、`application/runs.py` | 在事务内接收输入并建立任务身份；不读取默认模式 |

内部现有的 `task_scope_required` 表示当前执行是否需要任务身份及归属边界，它不是可选择模式。普通会话启用此边界。独立工作流先通过 `conversation=False` 解析节点权限，再由 `WorkflowRunService` 根据节点是否声明任务协调工具接入任务服务。会话调用的工作流继续继承父级约束。

需要模型的接收过程会先检查主模型、意图模型及包装依赖中的显式凭据引用。缺失、撤销或用途／工作区不匹配的记录在创建会话和运行前被拒绝，返回配置指引；不解密秘密、不发送试探请求、不自动替换模型。实际调用继续重新检查凭据，配置预检不能代替运行时权限和撤销检查。可选备用及延后使用的摘要／记忆模型维持各自实际调用时的校验。

明确声明协调工具的工作流主节点可调用原任务服务；`workflow_coordination_allowed()` 只识别运行时设置的工作流主节点身份，拒绝已有委派任务身份。此例外仅覆盖协调工具，不允许 Shell、任意写入或嵌套工作流绕过隔离；工作节点仍不能再次委派，节点与祖先的权限交集仍执行。

## 主图与后台任务

`runtime/driver.py` 负责模型资源、原生图、事件投影、取消和安全恢复。`runtime/main_graph.py` 组织上下文、意图、执行、验证/修复和答复。删除模式交接不改变这些阶段的质量职责。

主图使用 LangGraph 的状态、检查点、中断和继续机制；后台任务由 `agent_task_scheduler.py`、`agent_task_coordinator.py`、`agent_task_tools.py` 运行。用户提问、权限确认或子任务等待仍保存到各自原生恢复边界，不新建一个“切换目标运行”。

修复指令标记为内部 `verification_repair` 上下文，不能冒充新的用户输入。最终答复的 `FinalResponseContext` 去除这类已经消费的修复指令、旧失败报告和所交接检查源码，保留真实用户要求、记忆及最新交付与质量结论。它只改变最终模型的输入视图，不删除执行日志或检查点；修复指令在首次消费前仍按现有上下文保护规则完整保留。

最终摘要启动指令另标记为 `final_response`。在最终模型输入视图中，服务指令与最近交付、验收结论放入明确标注来源的系统上下文，结论正文只作为数据；真实用户消息继续保留在用户角色中，避免英文服务指令被误认成用户改用英语的新请求。最终调用仍不提供执行工具，不增加模型请求，也不更改原始消息或恢复状态。

`application/development_routing.py` 继续识别新目标与延续目标，`persistence/development_repository.py` 保留开发目标、执行 epoch、预留与结算。执行 epoch 不再绑定某种模式，而是继续防止过期运行或租约写入。

## 通用工作合同和文件安全

`domain/agent_tasks.py` 的 `AgentTaskContract` 使用 `analysis`、`implementation`、`verification` 区分职责，并通过所需能力、验收要求、排除目标、依赖和精确写文件清单约束任务。它不代表固定内置角色。

`runtime/task_bindings.py` 编译任务提示词及允许工具；`runtime/collaboration_policy.py` 在调度时阻止越权工具。`task_file_policy.py`、`persistence/file_ownership.py`、工作副本和操作账本继续检查路径、归属、epoch、活跃租约、原子写入及副作用状态。

`AgentTaskTools.start()` 对服务托管验证额外检查合同用途，只接受 `verification` 合同；它不能以验证身份承接带写权限的实现合同。普通协调者仍可按原有文件归属和能力规则启动实现任务。

任务约束的只读控制集合使用实际工具名 `use_skill`，不会把技能加载误当作不可约束的外部副作用。加载仍检查冻结技能目录、实时可用性和 Agent 工具权限，技能内容不授予写入或执行权限。正式验收子任务因真正的任务约束保存中断时，上层传递具体阻塞原因及任务、调用身份，不以「模型没有有效报告」替代原始原因；未完成检查仍保持未通过。

`resume_scope_tasks()` 不因新运行的约束更新而恢复上一运行由验证流水线托管的检查。当前流水线负责选择固定输入、复用有效证据和调度必要验收，避免同时启动旧检查。原运行内的约束恢复和原开发子任务恢复保持不变；旧任务、检查点及已有回执不删除。内置 `zeek-verification` 技能从指定检查、变更范围及已有证据开始，仅为具体依赖或缺失验收问题扩展读取，不要求扫描无关的相邻测试目录。

共享指导 `zeek.coding/20` 要求先获取缺失的前置说明或接口事实，再展开详细设计；服务已报告的环境事实不应再次作可用性探测，版本读取须针对具体兼容性问题。清单中已有可能匹配的实现时，先观察其真实入口及相关源码，再决定复用或改写；新输出目录不意味着必须重写。用入口标题、清单声明名称核对用途，不能把通用文件名当成功能匹配。已知不存在的目标可使用原创建专用写入，不要求先列出不存在的路径；邻近测试只为实际依赖或缺失断言读取。实现阶段遇到控制器或集成接线变化，须在交付前通过实际入口测试必要行为；核心单元、语法和元素名称检查不能代替控制器行为。验收使用独立、精简的只读指导，不再携带实现文件编辑指导；证据已解决指定问题时直接提交正式报告，不为制造读取回执而重读源码。这些调整不增加强制架构阶段、模型调用或 Token 配额。

`project_entrypoints.py` 为现有项目概览的根条目补充可用的 `index_title`：只读取根 `index.html` 和已列直接子目录的同名入口，保持原读取体积、目录数量和时限，不递归搜索，不执行 HTML 或脚本。每次读取前后均经现有读取授权，拒绝、撤销、链接、超大或非 UTF-8 内容均不输出标题。标题仅作为不可信导航数据，不能证明源码相同、功能匹配或质量通过；子任务仍使用原固定私有视图，不加载宿主项目概览。

实际执行过的忠实检查可以证明其覆盖的当前行为，不因检查源码未保存为项目文件就自动追加另一层测试。用户或项目明确要求的回归测试仍然必须满足；缺失行为、失实夹具及实际失败不会因此通过。判定文档或合同不符时先找出具体约束，不把正面例子扩张成没有声明的排他规则。

首次测试应声明真实源码、测试、夹具与配置的依赖闭包，不为方便直接纳入包含无关文档的目录。已纳入输入的任何文件变更仍会正确作废旧回执；测试确实读取文档时不能将它排除。Node 示例使用明确支持的测试文件参数，不把目录参数等同于自动发现。

需要逐字复用现有文件时，使用已有 `write_file` 的 `source_path` 与 `source_digest`，省略 `content`。源码来自当前已准入视图，按原始字节复制，不经模型重新输出或 UTF-8 换行转换。来源必须具备独立的 `read_file` 权限、当前摘要匹配；目标仍检查写权限、精确归属和 `expected_digest`，省略目标摘要只能创建新文件。复制只支持工作副本相对路径；外部绝对路径写入仍使用仅正文的原有接口。不能从实时宿主读取子任务快照中不存在的内容。

复制复用原文件操作账本、前后快照、原子写入、候选交付和集中发布，不增加复制工具、临时目录或发布旁路。原逻辑调用已成功时直接返回旧回执，即使来源后来消失也不再复制；未知结果仍先核对，不能盲目重放。历史写入投影只有实际完整正文或校验后的文件快照才能替代旧源码，复制引用本身不能充当完整正文。复制不证明新入口正确，必要测试及正式验收继续执行。

省略 `read_file.max_lines` 时，剩余文本不超过原有 2,000 行及输出字节边界则一次返回，否则维持 200 行分页。显式页长保持原值。省略 `read_artifact.max_chars` 时，剩余文本不超过原有 16,384 字符则一次返回，否则维持 2,000 字符分页；显式字符分页不变，超出总长度的 offset 返回可操作的参数错误。这只减少小文件和短日志尾页，不新增 Token 配额，不扩大文件或产物归属范围。工具说明、有效示例及子任务私有视图指导与行为同步。详见[源码复用与默认分页验证](../../verification/core-service/source-reuse-pagination-2026-10-19.md)。

实现交付、候选环境与集成继续使用 `runtime/task_delivery.py`、`runtime/task_publication.py` 等现有机制；没有引入另一套临时目录或补丁协议。主 Agent 与子任务仍不能并发覆盖同一归属文件。

## 模块验证、回执和恢复

`runtime/module_pipeline.py` 与相关 guard 保留依赖调度、交付版本、局部检查、集成检查和原任务范围内的修复。`verification_stage.py` 保留并行只读检查、适用门禁和有界策略恢复；删除的只是跨模式搬运报告与修复计数的代码。正常检查点中的状态仍由原图保存和恢复。

`verification_delta.py`、`review_sources.py`、`verification_reuse.py`、`scoped_receipt_reuse.py` 等现有机制继续按输入身份复用检查与已观察源码。完整可见的分页证据按同一文件摘要合并；预览、压缩历史和输入变化不能冒充当前完整源码。

大差异不再采用正文全部移出上下文的策略：保持现有合同大小边界，优先直接提供放得下的完整文件差异，其余正文保存于同一不可变产物。`inline_patch_paths` 和 `full_source_paths` 明确已提供的完整差异及完整新增文件；清单、遗漏原因、前后版本与行数继续保留。只有匹配当前快照且确实附带完整差异的条目计入源码输入证据；未附带正文、二进制及未完整读取的产物不能冒充覆盖。旧纯预览合同仍按原规则处理，不重建已接收合同或重放工具。源码输入可用不等于检查通过，必要行为、命令回执、归属、隔离与环境校验仍独立执行。详见[模型耗时优化与对照](../../verification/core-service/verification-model-latency-2026-10-19.md)。

`review_sources.py` 在完整观察、摘要及前后版本均匹配时保留旧源码 `line_count`；若新依赖问题确实需要重读，可一次请求完整的工具允许范围，避免因未知文件长度再增加一次模型往返。缺页、压缩预览及版本改变仍不被视为完整观察。

`verification_handoff.repair_check_sources()` 通过原有 `reusable_processes()` 校验，向修复阶段提供已报告、执行成功的只读子任务检查源码。小源码直接作为数据交接，大源码完整存入不可变上下文产物并给出引用；不截断后冒称完整。后续报告引用的旧验收进程可提供其原始检查代码，但不会转移子任务工具权限。修复者仍须检查夹具前提、实际覆盖并遵守原文件归属；源码数据不是执行许可，也不表示改动后的代码已通过，实际命令仍走原回执、隔离、代际和恢复规则。

读取既有 stdout／stderr 时，`artifact_tools.registered_process_output()` 核对产物的完整标识、实际进程记录、该记录登记的对应输出 ID，以及运行所属会话。只凭产物 `origin` 声称某个进程或只有进程保留引用均不能获得读取权。登记的完整命令输出虽按原始字节保存为 `application/octet-stream`，仍可在严格 UTF-8 解码后分段读取；其他二进制产物、非法 UTF-8、导入产物和其他会话仍按原规则拒绝。这也支持已有输出，不修改其不可变元数据、不重跑命令，不将日志可读性当成当前回执有效性。

共享的重复观察保护改名为 `runtime/implementation_progress.py`，工作流能力校验改名为 `runtime/workflow_capabilities.py`。两者继续用于唯一执行体系；保留有界循环保护和受控工作流边界，不保留旧 Build 分支。

操作的逻辑身份及结果仍由 `application/operations.py` 管理。删除了仅为跨模式转移待审批操作而存在的绑定逻辑，原任务内的审批、中断后原工具继续、已完成结果复用和未知结果拦截仍然存在。

## 已删除内容

- `builtin/build_mode_prompts.py` 及双主 Agent 构造循环。
- `domain/mode_handoffs.py`、`api/mode_handoffs.py`。
- `application/mode_handoffs.py`、`mode_handoff_configuration.py`、`mode_handoff_commit.py`、`mode_handoff_inputs.py`。
- 模式交接的两张表、repository、后台服务、调度拦截器及 `handoff_intent.py`。
- `runtime/build_mode_transition.py`，以及只用于模式切换的临时主 Agent 执行权表和访问分支。
- 旧 Build 独有的 `bounded_repair` 图和原始变更文件集裁剪分支；修复统一使用原受控主 Agent 路径。
- 会话、运行、开发目标中的模式字段；配置中的 `default_agent`、`collaboration_mode` 和跨模式交接信息。
- `/build` 命令、模式专用客户端组件、翻译、图标映射、样式和相应旧测试。

普通的任务接管、文件归属表、开发执行表和操作恢复没有删除。沙箱环境、Provider 认证等无关的 `mode` 字段保留。

## 客户端与契约

`Composer`、`ComposerSettings`、`SessionFields` 和 `SettingsPage` 不再读取或提交模式，也不再轮询交接状态。工作流新节点的默认引用改为 `builtin:zeekagent`，上下文主 Agent 显示为 ZeekAgent。

维护后的 OpenAPI 为 `1.0.0-rc.88`。JSON/YAML、TypeScript 模型、验证器、Rust 操作表和字段目录统一从当前契约更新。具体删除的操作与请求字段见[接口说明](../../reference/api/single-execution.md)。

## 开发数据及验证

`persistence/database_schema.py` 使用 `current-9`。旧格式检查在服务打开数据库时拦截，不进行静默字段转换或旧检查点兼容执行。开发客户端使用正常默认启动方式，数据初始化范围仅为默认 `core-dev` 目录；项目源码、ZeekTest 和其他工作区目录不在清理范围内。

本次验证结果、构建和启动证据统一记录在[实施验收](../../verification/core-service/single-execution-2026-10-19.md)。本地测试通过不等于重新验证了所有真实供应商、沙箱平台或长任务性能。
