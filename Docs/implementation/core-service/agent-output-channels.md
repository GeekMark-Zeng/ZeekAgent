---
status: current
reviewed: 2026-11-03
---

# 子 Agent 的用户回答与协作信息

子任务同时保存可读回答、技术报告和执行状态。三者用途不同：执行正常结束不表示质量通过，受阻报告也不等于执行崩溃。最终完整交付由主 Agent 在质量门禁结算后负责。

## 两种输出，共用一次完成请求

分析、开发和验证的模型完成 Schema 都要求非空 `user_answer` 与技术 `summary`；开发、验证还必须提供原有标准、发现、路径、回执等事实字段。下面是验证完成的格式示意：

```json
{
  "user_answer": "这部分逻辑检查已结束。键盘操作已覆盖，但浏览器中的实际布局还需要验证。",
  "status": "blocked",
  "summary": "Technical coverage and the remaining browser evidence requirement.",
  "findings": [],
  "affected_paths": [],
  "dependency_paths": ["game.js"],
  "process_ids": []
}
```

此例只说明格式，不能作为任务通过的证据。

- `user_answer`：几句话说明本项工作的结果、实际影响和剩余问题；不罗列内部 ID、回执、重复源码，不宣称整个项目已经完成。
- `summary`、`criteria`、`findings`、依赖路径、`process_ids` 等：供主 Agent、验证服务和恢复逻辑使用的技术交接。
- 分析类任务使用 `AnalysisReport` 完成契约。有效普通分析文本可在本地转成包含摘要和回答的结果，避免为同一事实再次生成；空结果和错误的技术结构仍按有界机制处理。

不增加润色 Agent、翻译调用或模型轮次。主 Agent 下发任务时在必要上下文中说明用户回答语言；正式验证沿用实施交接的会话语言，明确区分英文代码要求和回答语言。这是生成时的语言约定，不会在保存后用替换规则改写模型原话。

## 数据流与恢复

```mermaid
flowchart LR
    A[子 Agent 原有完成请求] --> B[事实报告与必填自然语言回答]
    B --> V[本地校验实际结果]
    V --> C[同一事务保存 Invocation 与可读消息]
    C --> D[客户端：回答及终态]
    C --> E[task_result：移除展示字段]
    E --> F[主 Agent、质量核验、恢复]
    C --> G[内部协作报告与执行记录]
```

完整结果保存在现有 `Invocation.structured_result`。`finish_invocation` 在同一个事务中发布子任务的普通助手结果消息，标记 `agent_task_answer`、来源和报告摘要指纹，再提交终态；UI 和轨迹不再只能依靠可选字段猜测是否有回答。协调返回值仍从副本中移除 `user_answer`，保留完整技术报告；恢复使用相同投影。

交接结果额外包含 `user_output`：说明回答在子任务会话中直接展示、来自模型还是保存事实，并明确回答正文是有意省略、不是漏答，也不是验收证据。实测曾出现子任务已经展示中文回答，父 Agent 却因只收到 `summary` 而声称没有回答的矛盾；这项通道元数据用于消除该误判，不复制回答正文或增加一次模型调用。详细结果、精简任务视图及完成事件均传递该信息，防止等待或接受工具再次丢掉提示。恢复投影保留相同元数据，执行中的旧结果不宣称完成回答已经可用。

已结算 Invocation 的幂等重试直接返回保存结果，不再次发布消息；消息发布失败则整个结算事务回滚。等待输入、等待审批及暂停不能发布完成回答。执行代次、租约、防重放及未知操作核对继续使用现有机制。

模型契约要求两部分内容，不等于可以假设所有服务商都严格执行。模型确实漏写、只返回空白或错类型的回答时，保留有效技术报告，发布明确标注为 `recorded_result` 的任务结果说明；不会伪装成模型原话，不会据此宣布质量通过，也不会为了显示文案重跑工具。原生格式解析器若拒绝已有完整事实，也先做本地校验；只有技术报告无效时才沿用原有有界格式修复。

格式修复时，服务直接保留原报告中已经通过字段校验的事实及原始可读回答，不再要求模型重新复制后逐字一致。修复结果仅补充或纠正其余字段，仍须通过完整 Schema 和回执准入；状态、发现和验收条目不能借格式修复改写。原回答缺失，或服务因原始矛盾／未知结论保守改为受阻时，沿用保存事实的展示回退，不发布格式模型新生成的成功文案。这样事实和展示来自同一次观察，不增加润色调用或重新执行已完成的工具。

没有新增数据库列或表，仍为 `current-10`。存储读取允许已存在的报告缺少回答，而新模型调用的 Schema 要求非空字符串，两者不是同一个边界。旧记录只在界面根据保存事实展示结果，不回写历史、不发起润色模型。状态、验收标准、发现和回执校验不变，展示内容不能授予工具、路径或审批权限。

## 纯文字分析的准入

真实界面测试另发现：在已有其他开发任务保留文件归属的工作区中，新建纯文字分析任务也尝试冻结项目文件，因没有自己的开发基线而被拒绝。这不是模型或报告格式错误；原有快照准备把无需项目文件的分析任务也当成了文件任务。

只对明确声明 `purpose=analysis`、`requested_capabilities=[]`、`read_paths=[]`、无写入文件、无任务依赖和模块归属的合同跳过工作区基线准备；恢复同一任务使用相同判断。子 Agent 再核对封存的执行绑定，仅允许协调阻塞工具时不准备工作区副本、文件指令或外部工具。主 Agent 的权限、租约和任务约束仍照常检查。省略能力或读取范围不等于空范围，具备文件读取、验证或编辑能力的任务继续使用原有基线与隔离流程。

分析报告格式修复只要求分析摘要与用户回答，不再沿用验证报告的 `blocked` 状态、文件路径和进程回执要求。开发与验证报告保留原有事实锚定和有界修复。

## 客户端展示

子 Agent 会话只呈现面向用户的回答，不再提供“回答／Agent 信息”视图切换：

- 通过标题栏智能体列表打开子任务后直接展示已成功结算的用户回答。纯文本分析保持可阅读；实际执行失败显示保存的错误摘要。
- 技术报告继续用于父 Agent 协作、质量判定与恢复，不在子任务回答面板提供独立入口或原始报告展开。
- 正常结算的报告另列“执行已结束”，检查结论仍显示受阻、失败、待接受等。负面检查使用警示标识；实际执行错误仍使用错误标识。
- 旧记录或未按约定返回回答的记录显示“根据已保存报告整理的任务结果”，说明交付、通过报告、发现问题、受阻或跳过的实际含义，不再展开机器摘要。不会只留下“没有回答”的占位提示，也不会把历史报告改为通过。
- 恢复中的 Invocation 不展示上一轮保存的最终回答。权威检查结论、过期证据和未收集报告沿用原判定。
- 主会话与子任务会话仍分别保留滚动位置；切换不改变真正的 Invocation 上下文归属。删除仅为信息视图服务的通道状态、样式和滚动分支。用户引用的 JSON 仍作为用户输入显示，不按助手报告过滤。

原始报告仍可追踪。最终完整交付由主 Agent 在质量门禁结算后给出。

## 代码位置

| 位置 | 职责 |
| --- | --- |
| `CoreService/src/domain/agent_reports.py`、[execution/runtime/structured_output.py](../../../CoreService/src/modules/execution/internal/runtime/structured_output.py) | 新完成 Schema 的非空回答约束、存储读取与本地规范化 |
| `domain/task_reports.py`、`domain/verification.py` | 原有事实字段和校验 |
| [agent/runtime/agent_task_tools.py](../../../CoreService/src/modules/agent/internal/runtime/agent_task_tools.py)、`builtin/report_examples.py` | 双通道说明和有效示例 |
| `domain/task_execution.py`、[agent/runtime/file_tools.py](../../../CoreService/src/modules/agent/internal/runtime/file_tools.py) | 封存权限下的纯文字任务不准备项目文件环境 |
| [agent/runtime/agent_invocation.py](../../../CoreService/src/modules/agent/internal/runtime/agent_invocation.py)、[agent/runtime/task_results.py](../../../CoreService/src/modules/agent/internal/runtime/task_results.py) | 原有持久化结算、协调与恢复投影 |
| [storage/application/task_answers.py](../../../CoreService/src/modules/storage/internal/application/task_answers.py)、[storage/application/execution.py](../../../CoreService/src/modules/storage/internal/application/execution.py) | 与终态一并原子保存可读消息，幂等恢复 |
| `StudioClient/src/features/conversation/AgentTaskOutput.tsx` | 用户回答、旧记录及运行状态处理 |
| `RecordedTaskAnswer.tsx`、`MessageView.tsx` | 有来源标记的事实结果说明 |
| `agent-execution-status.ts` | 区分负面检查与实际执行失败 |

完整架构见[create_zeek_agent 实现](create-zeek-agent.md)，原真实任务见[Circuit Courier 验证记录](../../archive/verification/core-service/normal-session-circuit-2026-10-21.md)。

## 验证与性能边界

回答与技术信息在同一次完成请求中生成，不增加润色或翻译模型。验证应覆盖原子发布、回滚、幂等、格式缺失、旧记录、报告事实和权限恢复；模拟 Provider 与真实生成分开记录，方法见[当前验收要求](../../verification/README.md)。历史调查见[归档片段](../../archive/maintenance/retired-current-sections-2026-10-28.md)。
