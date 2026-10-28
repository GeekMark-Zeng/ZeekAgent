---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 意图分析与规划路由

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [子 Agent](subagents.md)

版本 13 接入独立意图分析和规划路径；版本 14 继续接入[自动验证与受限修复](verification.md)。needs_verification 表示需要执行的检查，最终结果读取实际阶段报告。

## 配置

```yaml
settings:
  pipeline:
    enabled: true
    intent: auto
    intent_model_ref: null
    intent_max_output_tokens: null
```

用户和项目配置按既有覆盖规则读取，接受 Run 时冻结；默认复用主模型，也可选择独立轻量模型及其已配置备用链。禁用阶段图或将 intent 设为 off 时不解析独立意图模型。服务配置管理 HTTP 接口的完整交付继续由 I21 承接，当前使用上述 YAML 配置。

意图调用默认不设额外额度：省略或 null 时继承该候选模型的 `max_output_tokens`。显式值接受正整数，实际发送值取该配置与模型上限的较小值，不再设置 4096 的写死上限。输出预算也可能被 Provider 计入的推理 token 消耗，不能只按最终 JSON 的长度估算。用户或项目显式配置的较低上限继续生效，运行时不会自动扩大或反复提高预算。

auto 对没有工作区的会话和简单问候跳过单独分类，避免所有问答多付一次模型成本；always 用于要求每轮分类的场景。明确选择 Plan 模式时，规划边界已经确定，不通过额外分类把它改成 Build。所有跳过均记录理由。

## 原生结构化调用

意图模型不获得文件、网络或委派工具，仅使用 LangChain 的结构化输出机制。根据实际模型能力选择 ProviderStrategy 或 ToolStrategy；备用模型仍经过已有目标授权、能力和重试边界。没有结构化/工具能力或结果未通过 schema 时停止本轮后续派发。

分类读取本轮原始用户文本与已生效输入，保留输入顺序，图片仅按数量表示；最近的少量助手文本作为明确标记的上下文摘录。每次模型调用仍记录实际输入 digest、来源、模型和用量。分类器 JSON 不作为普通助手对话注入历史；PhaseSummary.intent 和 details.public_outputs 保存分类及 Provider 公开输出，用于审计。

## 路由与权限

- question/research 和简单修改直接进入主 Agent；debug 保留直接诊断路径。
- moderate/complex 的 code_change 或 needs_plan=true 的改动先规划，再完成用户已授权的 Build 任务。
- intent=plan 或显式 Plan 模式只产出计划，不执行实现；会话模式本身不被分类器修改。
- 规划工具视图只允许受控读取及 `.plan/` 的 write_file 例外；可委派目录只保留只读定义。用户强制指定与该范围冲突的可写 Agent 时，在实际子派发前拒绝。
- 复杂 Build 的强制子任务在规划后进入执行范围；纯规划的强制只读子任务先提供报告再产出计划。父级权限、实时禁用及当前执行代次继续校验。

## 2026-09-19：规划阶段与会话模式分离

修复 Build 任务的内部规划阶段错误注入「当前是 Plan 模式，等待用户切换 Build」指令的问题。规划节点现在向模型声明本轮冻结的真实模式，同时保留只读及 `.plan/` 写入限制；复杂 Build 完成规划后仍由服务自动进入执行。执行节点明确以当前 Build 模式为准，避免历史助手消息中的 Plan 描述继续阻止实现。实际 Plan 任务仍等待用户明确切换，不因此扩大权限。

计划文件的 `write_file` 成功回执指向会话托管工作副本，并提供 `after_file_artifact_id`；原始项目目录不会自动出现该文件。客户端应通过公开 Operation/Artifact 接口展示已确认的计划及内容，不能仅凭助手提到文件名就声称文件已落地。

本次不改变 HTTP/SSE 结构、冻结配置或现有规划/执行路由。验证与提交记录见[实施记录](../implementation.md)。

## 2026-09-19：意图输出预算与冻结兼容性（rc.71）

现场 `run_e895818b5e5a4f1580fa52ce2cfaa379` 在意图分析时耗尽旧默认 512 token，仅收到推理内容，没有可校验的 JSON 决策，因此尚未进入本轮实现。将默认上限修正为 4096，使未显式指定预算的新 Run 留出结构化结果空间；模型上限、显式预算和原生结构化校验继续有效，不把无效回复猜测为某个意图。

此修复不回写用户或项目配置，不迁移历史 Run。已经接受的 Run 仍使用原冻结值，包括 512；同一 Run 的恢复不会换成新默认。升级服务后，新一轮才会按当前配置重新冻结预算。显式设置 512 的配置仍保持 512，可按需要由用户调整。API 字段、范围和 HTTP/SSE 形状不变，机器规范仅同步默认值及 rc.71 版本，详见[兼容性记录](../../../reference/api/breaking-changes.md)。

规划仍使用原生 create_agent；外层 StateGraph 根据结构化结果选择节点。没有写第二套 Agent 循环，也没有引入 Deep Agents。框架核验使用 docs-langchain/reference-langchain MCP，公开接口见 [结构化输出](https://docs.langchain.com/oss/python/langchain/structured-output)、[AutoStrategy](https://reference.langchain.com/python/langchain/agents/structured_output/AutoStrategy)、[ProviderStrategy](https://reference.langchain.com/python/langchain/agents/structured_output/ProviderStrategy) 和 [ToolStrategy](https://reference.langchain.com/python/langchain/agents/structured_output/ToolStrategy)。

## 2026-09-19：默认继承模型预算与继续计划路由（rc.72）

先前把默认值改成 4096 只缓解了故障，没有证明这个阶段额度合理。现在默认使用模型自身配置；保留显式额度，旧 Run 已冻结的 512/4096 等数值不回写。`needs_plan=false` 不再被 moderate/complex 复杂度覆盖，继续已确认计划时直接进入执行；需要规划的 code_change 仍由 needs_plan=true 决定，intent=plan 仍只规划。

实际 Run `run_46c26771eee94be3a86283736114ee0a` 的 needs_plan=false 被 moderate 复杂度覆盖，文件拒写发生在 plan:started 区间，进入 execute 后同名文件写入成功。Shell 拒绝另受 Agent/执行模式权限控制，不是 Token 额度，也没有在本次放宽。限制盘点及竞品依据见[限制与额度依据](limits-and-budgets.md)。
