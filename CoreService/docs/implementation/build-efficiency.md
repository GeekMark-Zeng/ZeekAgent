# Build 执行效率与验证边界（v36）

本文记录 `file_tool_version=36` 的实际实现。目标是减少重复模型往返、过期代码载荷和重复命令，同时保留文件冲突保护、真实测试证据、独立审查及权限边界。这里的 v36 是冻结运行中的工具契约版本，不是应用安装包版本。

本页记录v36发布时的基线；当前新运行使用v38，后续改动及实测见[v38专项分析](build-efficiency-v38.md)。已经冻结为 v35 或更早版本的运行继续使用原有版本路由和工具契约；恢复旧运行不会自动改成新的规划路由、批量编辑接口或写入历史投影。验证时应分别覆盖新运行和旧运行恢复。

## 优化依据与测量范围

改动前的网页马里奥任务到达 3,600 秒活动时间上限后暂停，尚未完成。该运行记录包含：

| 观测项 | 记录 |
| --- | --- |
| 成功完成的模型调用 | 114 次，累计约 3,312 秒 |
| 工具调用 | 145 次，累计约 100.93 秒 |
| 文件指纹冲突 | 15 次 |
| 实际命令进程 | 0 次 |

模型和工具统计的计时范围可能有包含关系，不能简单相加为总运行时间。主要瓶颈是大量模型轮次，以及缺少实际执行反馈后持续静态检查和修改；不能将一小时耗时解释为磁盘写文件慢，也不能全部归因于独立 Plan。

受控请求样例中，过期完整写入历史投影使模型请求体积下降约 **82.1%**，连续编辑历史样例下降约 **75.9%**。这些数据衡量样例请求载荷，不代表真实任务耗时减少相同比例，也不是模型质量分数。目前没有完成真实模型、相同任务和相同验收标准下的端到端耗时对照，因此不承诺固定完成时间或固定加速倍数。

## 当前 LangGraph 节点流程

以下是启用默认 pipeline、没有显式指定专家时的实际主图。节点名对应 [main_graph.py](../../src/zeekagent/runtime/main_graph.py)。

```mermaid
flowchart TD
    start([START]) --> context["context<br/>组装上下文与验证基线"]
    context --> intent["intent<br/>结构化意图判断"]
    intent --> prepare["prepare<br/>选择规划或实施路径"]
    prepare -->|v36 普通 Build| dispatch["dispatch"]
    dispatch --> agent["agent<br/>主 Agent 模型与工具循环"]
    agent --> executed["executed<br/>记录实施阶段结束"]
    executed --> verify["verify<br/>验证子图"]
    verify -->|有适用检查| prepare_response["prepare_response"]
    prepare_response --> response["response<br/>只读汇总实施与验证证据"]
    response --> conclude["conclude<br/>阶段结束记账"]
    verify -->|无适用检查| conclude
    prepare -->|显式 Plan 或仅规划请求| planner["planner<br/>仅规划工具范围"]
    planner --> plan_done["plan_done"]
    plan_done -->|仅规划| conclude
    plan_done -->|旧冻结版本的先规划后实施| dispatch
    conclude --> finish([END])
```

图中的 `agent`、`planner`、`response` 是原生 `create_agent` 子图，不是一次模型调用。主 Agent 内部仍然执行 `model → tools → model`，直到返回本阶段答复或遇到明确的等待、权限、恢复边界；只有实施循环返回，才进入 `executed → verify`。

其他实际分支如下：

- 显式指定专家时，`dispatch → forced_delegate → specialist_results` 使用原生 `Send` 分派，随后进入主 Agent。仅规划请求会使用规划权限范围的专家，再进入 `planner`。
- pipeline 关闭时没有 `intent` 节点路径，使用 `context → prepare → dispatch → agent → conclude`；Plan 模式本身仍约束工具范围。
- 没有构建验证阶段时，`agent` 直接连接 `conclude`。是否验证同时取决于工作区、配置、变更和意图，不能仅凭图中存在 `verify` 就认定执行过测试。

验证子图对应 [verification_graph.py](../../src/zeekagent/runtime/verification_graph.py)：

```mermaid
flowchart TD
    start([START]) --> select_pending["select_pending<br/>选择缺失或已失效检查"]
    select_pending -->|有待执行测试| test_one["test_one<br/>逐项执行测试检查"]
    test_one -->|还有测试| test_one
    test_one -->|测试调度结束| dispatch_reviews["dispatch_reviews<br/>捕获审查基线"]
    select_pending -->|没有待执行测试| dispatch_reviews
    dispatch_reviews -->|有审查或 lint| review_one["review_one<br/>并行执行相互独立的检查"]
    dispatch_reviews -->|没有待执行检查| assess["assess<br/>汇总与快照有效性检查"]
    review_one --> assess
    assess -->|通过| finish([END])
    assess -->|快照不稳定且未达到重试上限| select_pending
    assess -->|失败且允许修复| repair["repair<br/>根据失败证据修复"]
    repair --> select_pending
    assess -->|阻塞或达到上限| pause["pause<br/>等待用户处理未验证项"]
    pause -->|用户选择带限制结束| finish
```

自动选择仍保留普通代码变更的 tester 与 code-reviewer；文档变更按现有规则选择检查。默认自动修复上限保持三次。测试 Agent 可能补写测试，因此测试与审查没有被无条件同时启动；报告仍需要对应稳定文件状态。

## Build 默认直接实施，独立 Plan 按用户意图进入

v36 普通 Build 不再因为分类器给出 `needs_plan=true` 就启动独立 Planner。主 Agent 可以说明简短实施步骤，但不要求先生成独立计划文档或进行一次独立规划调用。

用户明确选择 Plan，或者在 Build 中明确只要求计划而不实施时，仍进入规划范围：允许的计划文件位于 `.plan/`，不因此获得实现写入权限。v35 及更早的冻结运行仍保留原先 `plan_first` 路由，避免恢复和重放过程中更换阶段契约。

减少 Planner 调用不降低验证要求。主 Agent 的实施指令仍要求完成必要的定向检查，返回后由配置的验证阶段继续检查；不能通过额外手动委派几轮泛化审查来代替缺失的运行证据。

## 同一文件的批量 CAS 编辑

v36 的 `edit_file` 接受一个文件的一组有序编辑：

```json
{
  "path": "src/game.js",
  "expected_digest": "sha256:<current-file-digest>",
  "edits": [
    {"old_text": "const lives = 1;", "new_text": "const lives = 3;"},
    {"old_text": "speed: 2", "new_text": "speed: 3"}
  ]
}
```

上面的摘要是占位说明，真实请求必须使用当前文件的完整 SHA-256。一个请求最多 64 项编辑，旧的单项 `old_text/new_text` 形式仍兼容，但不能与 `edits` 同时使用。

服务先校验文件指纹，在内存中按顺序应用每一项，再通过现有写前检查、原子文件写入及操作回执提交。后续项匹配前一项编辑后的内存文本。任意一项匹配失败、存在未经 `replace_all` 明确许可的多个匹配或超过大小限制时，整批不写入文件。这个原子性范围是单个文件，不是跨文件事务。

这减少了同一模型响应中对同一文件连续使用旧指纹导致的自冲突，也减少了重复准备、快照及工具往返。外部修改检测和 CAS 防覆盖保护仍保留；新建与覆盖文件的权限和指纹要求没有放松。成功操作回执中的最新指纹可供下一次编辑继续使用。

实现入口：[file_tools.py](../../src/zeekagent/domain/file_tools.py)、[text_edits.py](../../src/zeekagent/integrations/text_edits.py)、[file_writes.py](../../src/zeekagent/integrations/file_writes.py)。

## 仅改变模型请求的写入历史投影

[write_history.py](../../src/zeekagent/runtime/write_history.py) 只处理有完整成功回执、配对无歧义且确实被后续文件版本替代的历史写入。失败调用、未完成调用、无法确认来源的结果和用户固定的上下文不会作为可丢弃的过期内容处理。

历史参数中的大段代码被替换为归档指针。完整原始工具参数保存在不可变 artifact，模型可以通过 `read_artifact` 恢复；会话历史、原始操作回执及检查点消息不会被这一投影直接改写。投影只传给当前模型请求。

最新完整 `write_file` 保留为内容锚点。连续 `edit_file` 历史只有在能取得归属、摘要和路径都匹配的完整写后快照时才替换旧链；可内联快照最大 32,768 字节，且至少净节省 1,024 字符。不能取得可靠内容锚点时保留更多历史，不推断文件内容。

这针对重复发送过期代码，不是依靠更早的通用摘要删减需求、验收标准或失败证据。最新快照仍有时效边界：后续操作和外部编辑可能使其过时，实际修改依旧要通过当前指纹校验。

## 复用命令证据，保留独立验证判断

[verification_reuse.py](../../src/zeekagent/runtime/verification_reuse.py) 为需要进程证据的检查提供主 Agent 已执行命令的候选回执，避免必然重复执行同一条已通过命令。

候选必须同时满足：

- 同一运行、generation、主 invocation、工作副本及受支持的本地执行上下文；不是其他会话或子 Agent 随意提供的进程 ID。
- 进程正常退出，退出码为零，操作已成功，操作／进程身份、命令摘要及输出引用互相匹配。
- 写前与写后快照均与当前验证快照相同，且捕获范围配置摘要相同。缺少新版本捕获配置标记的旧回执不复用。
- 检查完成、引用回执时再次捕获并校验；文件在检查前或检查过程中改变，原回执就不能支持当前状态的通过结论。

tester 仍需判断命令、输出、测试覆盖范围和当前依赖是否足以满足检查，不会因为退出码为零就自动跳过 tester 或标记验证成功。宿主包、忽略文件、外部服务及非确定性输入并不全部包含在工作区快照内；相关时应重新验证环境或重新运行命令。不同隔离容器环境的命令不借此互相复用。

提供给验证 Agent 的候选最多 8 条，总量限制为 24,000 字符，单个输出流预览最多 2,048 字符；截断会明确标记，并保留输出 artifact 引用。已有验证报告缓存、相关文件变更失效规则和验证修复上限继续生效。

## 无进展检测使用确切重复证据

[build_progress.py](../../src/zeekagent/runtime/build_progress.py) 检查完整工具往返的名称、参数、结果及状态，识别长度为 1、2 或 3 轮的连续相同循环。

- 第 6 次重复循环向模型加入实施进展检查点，要求获得新证据、完成定向检查、调整方法或报告实际阻塞；准备好时返回实施结果以进入验证。
- 提醒后仍达到第 12 次相同循环，则通过持久化问题等待用户指导。工作保持已保存状态，不把停滞判定为成功；回答后可从检查点继续。
- 成功修改、进程执行或轮询、委派结果及新用户指导会重置或隔断观测循环；新参数或变化的读取结果不会组成相同循环。

这里的 6／12 是相同循环次数，不是总模型调用次数、分钟数或任务复杂度上限。循环包含三轮工具往返时，12 次循环最多对应 36 轮相同往返。它不能检测所有低效率推理或持续产生不同编辑的过度实现，因此仍需配合实际执行反馈和验收标准。

## 工作区命令权限与单次提权

v36 将“仅工作区权限”用于可执行命令的工作区边界，不能只检查 `cwd` 就启动不受限制的宿主进程。普通工作区命令由操作系统执行边界约束：工作区及服务私有临时目录可写，必需的系统和已发现工具链目录只读，默认禁止网络及宿主交互访问。临时缓存和用户目录变量指向服务私有临时位置；存在的工作区 `.git` 被显式拒绝。

需要工作区外路径、宿主环境或边界内不允许的访问时，模型可以提出具体 `run_shell` 请求：

```json
{
  "command": "<the concrete command>",
  "cwd": "<the concrete working directory>",
  "sandbox_permissions": "require_escalated",
  "justification": "Explain the required access outside the workspace boundary."
}
```

这走现有持久化操作审批，用户批准的是该次具体操作，不会自动把会话永久改成完全权限。参数或目标变化、审批编辑与恢复仍要校验操作身份；提权不能绕过 Plan、Agent／父级硬权限上限、工具白名单或实时权限收紧。隔离容器运行也不能用这个字段悄悄切到宿主执行，必须另建获授权的运行。

实现入口：[shell_scope.py](../../src/zeekagent/runtime/shell_scope.py)、[shell_tools.py](../../src/zeekagent/runtime/shell_tools.py)、[workspace_process.py](../../src/zeekagent/integrations/workspace_process.py)。

### Windows MXC 边界与不支持的环境

Windows 本地工作区执行使用固定的 Microsoft eXecution Container **1.0.0**、x64 `wxc-exec.exe`。来源、MIT 许可证、包完整性和二进制 SHA-256 记录于 [vendor manifest](../../src/zeekagent/vendor/mxc/win32-x86_64/manifest.json)；启动时验证二进制摘要。

运行前探测要求当前系统提供支持拒绝路径和必要 UI 隔离能力的原生 `base-container`，并且不需要修改目录 DACL。配置明确禁止 DACL 修改回退。缺少二进制、摘要不符、系统不具备所需能力，或当前平台没有实现时，普通工作区命令在启动前失败并说明原因，**不会静默降级为不受约束的宿主命令**。

用户可选择支持的隔离后端，或者对明确的宿主命令进行单次审批；后者是权限变化，不是等价的工作区沙箱。工具链路径的只读可见范围和具体系统能力仍需纳入平台验收，不能将此实现描述为对所有操作系统及所有命令都无条件兼容。

外部来源见 manifest 记录的 [Microsoft MXC v1.0.0](https://github.com/microsoft/mxc/releases/tag/v1.0.0)；本项目行为以上述封装代码和固定策略为准。

## 验证与尚待衡量的效果

相关回归覆盖了普通 Build 不进入独立 Planner、旧冻结路由和仅规划权限、同文件批量编辑的全成全败、历史原文可恢复与固定上下文保护、命令回执复用及过期失效、重复循环提醒／暂停／恢复，以及执行边界和审批隔离。

这些检查验证的是优化机制及已有质量边界，没有将实际验收缩减为“没有崩溃”或“命令退出零”。真实任务评估仍需要固定模型与推理参数、相同输入、相同环境和相同验收标准，分别记录总活动时间、模型轮次与输入量、冲突／重试、实际测试结果和最终缺陷。没有完成该对照前，只能确认已减少的重复工作和受控请求载荷，不应报告未测得的端到端加速百分比。
