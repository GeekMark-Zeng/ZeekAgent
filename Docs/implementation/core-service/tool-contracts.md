---
status: current
reviewed: 2026-10-30
---

# 模型工具参数、示例与校验反馈

本页说明 Agent 实际收到的工具合同。范围覆盖当前固定内置操作工具、动态 `run_workflow` 入口、MCP 工具以及开发和验证报告。内部意图分类、摘要等模型输出协议不是 Agent 可选择的操作工具，其恢复规则见[Agent 执行与协作](single-execution.md)。本次检查与验证范围见[验收记录](../../archive/verification/core-service/tool-contracts-2026-10-17.md)。

## 工具目录

| 类别 | 工具 |
|---|---|
| 文件读取 | `read_file`、`list_directory`、`search_files`、`search_content` |
| 文件修改 | `write_file`、`edit_file`、`delete_file`、`delete_directory` |
| Git | `git_status`、`git_diff`、`git_log`、`git_commit`、`git_push`、`git_pull` |
| 命令、验证与进程 | `run_shell`、`run_validation`、`get_process`、`stop_process`、`run_browser` |
| 产物和网络 | `read_artifact`、`web_fetch`、`web_search` |
| 用户、技能和记忆 | `ask_user`、`use_skill`、`remember_memory` |
| 子 Agent | `start_agent_task`、`get_agent_tasks`、`wait_agent_tasks`、`reply_agent_task`、`cancel_agent_task`、`send_agent_task_message`、`report_agent_blocked` |
| 模块协作 | `configure_module_pipeline`、`get_module_pipeline`、`publish_module_delivery`、`accept_module_delivery`、`repair_module_deliveries` |
| 动态工作流 | `run_workflow`，使用本次冻结目录中的工作流身份和输入格式 |
| 动态 MCP | 本次获准且冻结的 MCP 工具名和输入 Schema |
| 验证提案 | `submit_verification`；符合准入条件的主 Agent 在有实际检查证据后可见，记录提案而非授权，见[自适应验证](adaptive-verification.md) |
| 结构化交付 | `DeliveryReport`、`VerificationReport`；由报告输出策略绑定，不作为普通操作派发 |

当前权限、任务合同、主／子 Agent 身份决定可见子集，表格不表示每次会同时暴露全部工具。同名工具还可能有工作区、外部绝对路径、任务协调和回复／审核等变体。

普通开发子任务通过 `DeliveryReport` 交接候选结果，由父 Agent 显式接收；不展示
`publish_module_delivery`。该工具仅向合同具有已准入 `owner_key` 且持有写文件范围的模块子任务注册，
发布时仍校验实际流水线和模块归属。声明写文件本身不构成模块发布授权。

## 示例如何到达模型

通用任务由 title、purpose、验收条件及精确文件表达职责，不提供旧角色选择器或同步 delegate_task。可选模板须由主 Agent 明确允许。详见[通用任务实现](create-zeek-agent.md)。

普通工具通过 `runtime/tool_contracts.py` 中的统一工厂注册。固定示例维护在 `builtin/tool_examples.py`，使用实际参数模型验证后写入工具说明中的 JSON 代码块；新增固定工具缺少示例时会拒绝注册。模块配置使用[当前参数示例](../../../CoreService/src/builtin/module_pipeline_example.py)，依赖、归属和验证规则见[执行实现](single-execution.md#模块验证回执和恢复)。

不能只在 Pydantic 的顶层 `Field(examples=...)` 中放示例：LangChain 构造 `StructuredTool.tool_call_schema` 时可能重建模型并丢弃这一层元数据。回归测试针对最终绑定并导出的工具检查示例，而不是只检查原始模型 Schema。

示例是合法的**参数格式**，不是可无条件执行的真实任务。路径、资源 ID、版本、摘要哈希、分支和用户引用必须替换为当前真实且已获准的值；示例不产生授权或执行证据。例如：

```json
{"program":"node","argv":["--version"],"write_paths":[]}
```

这是 `run_shell` 的只读探测格式；`argv` 只包含程序参数。显式 `write_paths: []` 避免把探测误声明为不限定写入范围的命令，仍要经过当前执行环境和命令权限检查。`run_validation` 使用固定快照输入，不能把文件示例当作存在或已归属的证明。

外部文件工具的示例使用绝对路径。`start_agent_task` 使用实际目的、验收条件及精确文件示例；`use_skill` 使用冻结技能 ID，调用时仍须选择当前可用技能。已配置模块流水线时，开发任务必须沿用注册的 `owner_key` 和精确文件；普通独立任务示例省略 `owner_key`，不能借示例建立另一个负责人。

只读合同的非空 `read_paths` 若在已准入快照中没有任何匹配输入，启动／恢复返回
`task_read_inputs_unavailable`，含 `baseline_snapshot_id` 和原选择器；没有启动工作 Agent。
原任务和恢复进度保留。先核对相对路径、捕获排除与其他未完成目标的文件保留，
不要用替代子任务或扩大读取范围重试。范围内仍有有效文件或空目录时可以启动；
新建文件、显式无文件输入及待交付声明依赖不因这项预检被拒绝。

## 动态工具的边界

MCP 和工作流的业务输入由外部目录决定，不能替用户猜出凭据、资源 ID 或必填业务值。系统最多检查前两个完整 `examples`，只展示可通过本地 JSON Schema 校验、大小受限且可标准 JSON 序列化的对象；没有声明示例时，只有 Schema 允许空对象才补充 `{}`。

没有可验证完整示例时，说明中明确标记缺失，提示按 Schema 和真实资源填写。不会生成看似可用的假业务参数。外部 Schema 的未验证 `examples` 注解从展示副本移除，真实字段（即使名为 `examples`）、枚举、默认值和校验约束保留。原始冻结 Schema 仍负责执行校验。

工作流示例包含实际冻结的 `workflow_id` 和匹配的输入。MCP 仍保留原有绑定元数据、目录摘要、审批和运行时权限。Schema 的外部 `$ref` 不触发网络下载，无法本地解析时要求修复目录。

## 校验反馈与恢复

用户回答提问后的恢复另有一个执行入口：先解析待定任务约束，再继续原工具和原回执。范围澄清使用独立的原生任务，避免覆盖原回答或改变工作流检查点；见[任务约束恢复规则](task-constraints.md#提问后的原工具恢复)。参数校验通过本身不会扩大工具权限。

| 情况 | 反馈与行为 |
|---|---|
| 固定工具参数不合法 | 返回错误工具结果，给出字段路径和违反的约束；最多展示 8 项，限制长度，不直接拼接整份原始参数。原执行函数不调用。 |
| 动态 MCP 参数不合法 | 本地 JSON Schema 校验返回字段路径、缺失字段、类型或约束，阻止远端执行；保留原权限和目录复核。 |
| 工作流输入不合法 | 返回 `/input` 下的具体字段问题，保留原错误代码与路径信息，不进入工作流执行。 |
| 缺少必需模块覆盖 | 汇总缺少的局部模块、需求和运行时关系；修正合同后重新提交，不自动补写计划或放宽路径。 |
| 普通工具调用参数不是有效 JSON | 通用工作 Agent 在原步骤最多纠正两次，仅保留原待处理工具和调用数量；不执行无效调用，不重放已成功操作，耗尽返回 `model_tool_arguments_invalid`。 |
| 报告格式不合法 | 将具体字段错误加入格式修复请求；仍是首次输出加最多两次格式修复。修复期间不提供执行工具，不重跑命令或文件操作。 |
| 权限、归属、版本、审批或未知结果冲突 | 继续由原执行层拒绝或等待核对；参数示例与格式修复不能绕过这些限制。 |

`edit_file` 保留精确匹配与整批原子写入。匹配不唯一时，错误给出最多五处从 1 开始的
`行:列`，不回传文件正文；模型可据此读取必要片段，增加唯一上下文。后续替换针对前序替换后的
内存文本计算；任一项失败都不落盘，原 `expected_digest` 仍有效，不需要仅为获取新摘要而重读整文件。
不会自动选择第一处、模糊替换或擅自启用 `replace_all`。

执行工具 JSON 格式纠正保留前八个无效调用各自的完整参数，不再只给出前 2,048 字符；
同时返回解析错误的消息、行和列，避免浏览器长场景在纠正时丢失后半段动作。
原参数作为不可信数据传给同一纠正请求，不自动修补、解析后执行或赋予权限。
原始请求容量和传输保护、两次纠正上限、待执行工具名/数量约束和检查点回执保持不变；
解析器拒绝异常深度或数值时给出安全边界原因，不让反馈生成本身崩溃。

`run_browser.entry_path` 与 `input_paths` 共用工作区根相对路径。例如入口为
`game/index.html`，输入可以声明 `['game']` 或该页面实际依赖的精确文件。入口没有被覆盖时，
校验错误定位到 `input_paths` 并给出配套示例；不会把入口自动改写或扩大输入范围。

两个报告工具提供经模型验证的格式示例，明确要求使用实际结果和证据。示例采用证据不足的 `blocked` 状态，不伪造通过；模型应根据真实任务返回状态，不能照抄示例结论。格式修复继续保留原结果、发现和进程回执的约束，证据不足不能被修复成成功。

`VerificationReport` 分项已经合法声明、但汇总 `dependency_paths` 漏列的依赖，可在本地按首次出现顺序补入。
仅当补齐后的整份报告通过原领域校验时采用；原始消息不修改。状态、摘要、发现、分项及
`process_ids` 全部保持原样，不能从分项自动扩充进程回执，也不能纠正路径拼写、取消发现或把 blocked 改为 passed。
后续快照、依赖存在性、权限与进程证据验证不变。其他错误仍走有界格式修复，不重新执行业务工具。

## 维护与验证

新增或修改工具时，应在同一批次更新实际参数模型、示例和可操作的反馈；通过最终注册入口测试模型可见示例，验证非法输入不会调用原执行器。身份相关的业务规则仍需对应执行测试，不能以 Schema 通过替代权限验证。

示例及本地参数校验不额外调用大模型或联网生成示例；只有已经发生的无效执行调用触发上述最多两次参数纠正。开销是工具注册时的本地校验，以及模型请求中有限增加的说明文本；没有声称对真实模型误参率或任务耗时的固定改善比例。详细测试数量和已知限制以验收记录为准。


`report_agent_blocked` 可用 `reason="contract_conflict"` 和 `conflicting_requirements` 上报任务要求冲突。引文至少两条且必须逐字来自该子任务的任务文本、上下文、验收条件、非目标或协调回复；不能用编造的冲突跳过覆盖。保持同一任务和检查点，主 Agent 通过带非空澄清的 `reply_agent_task(action="resume")` 继续。一般缺失信息仍使用默认 `missing_fact`。

私有视图的读取说明统一使用 `INDEX.md`、`src/config.js` 和 `.`。工作区根内的绝对读取别名仍解析到私有快照，不授予宿主读取权限；写入归属规则不变。UTF-8 分页错误反馈明确建议 `start_line/max_lines`，不把字节 offset 猜成行号。错误原因、阶段及恢复动作出现在任务摘要的 `failure` 中，详情和原证据继续保留。
