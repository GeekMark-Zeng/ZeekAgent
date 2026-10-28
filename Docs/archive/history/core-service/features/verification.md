---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 自动验证与受限修复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [对话阶段](conversation-pipeline.md)

版本 14 在 Build 执行后接入原生 LangGraph 验证子图。基线、结果和执行记录都属于当前 Run，Plan 仅制定计划，不进入实现修复。旧版本 Run 不自动获得新阶段。

## 检查选择

验证由实际工作副本变更或 needs_verification 触发。默认自动选择 tester 和 code-reviewer；仅 Markdown、文本或计划文档变化时选择审查，不强行执行测试。所有检查仍受主 Agent 允许目录、冻结模型、实时禁用和父子权限约束；无可用权限或模型能力时报告 blocked，不自动提高权限。

项目可以通过 settings.pipeline.verification 声明检查；配置在接受 Run 时冻结，checks 整项覆盖默认自动检查。paths 使用正向 gitwildmatch，存在实际变更时按路径匹配；没有文件变更但用户要求验证时允许执行声明的检查。未选中检查和关闭验证都会留下跳过原因。

```yaml
settings:
  pipeline:
    verification:
      enabled: true
      automatic: true
      max_repairs: 3
      checks:
        - name: unit
          agent: tester
          stage: test
          paths: ["src/**", "tests/**"]
          instructions: 按项目规则编写必要测试，只运行受影响的测试，并引用实际进程 ID。
          requires_process: true
        - name: review
          agent: code-reviewer
          stage: review
          paths: ["**"]
          instructions: 阅读变更和相关源码，报告可复现缺陷；不要修改文件。
        - name: lint
          agent: tester
          stage: lint
          paths: ["src/**"]
          instructions: 使用项目配置运行相关 lint；不要自动改写文件，报告实际执行结果。
          requires_process: true
```

test 检查依次执行，允许测试生成先结束；review/lint 随后用原生 Send 并行分派，共享服务与 Run 的并发约束。没有配置的 lint 命令不会被服务猜测为必跑命令。作用域 AGENTS 的自动注入仍由 I18 承接，当前专业 Agent 可以使用受控文件工具读取项目规则。

## 同一运行内的普通引导

普通steer推进generation时，验证仍比较同一Run最初捕获的文件树。服务从已确认的根检查点恢复原始基线，并校验Run、配置摘要、图版本、代次、线程和检查点身份；身份不一致或基线格式损坏时要求恢复核对。当前文件快照继续刷新，验证报告和命令收据仍按当前generation处理。

因此前一代次保留的修改不会丢失，已还原到原始内容的路径也不会被误报为新修改。独立新Run重新捕获基线，不继承上一轮的变更。这一机制基于不可变文件清单比较，与是否存在Git仓库无关。2026-09-22新增“写文件→普通引导→验证”的保留/还原两种实执行回归，以及身份不匹配保护；相关20项检查通过。

## 证据与失效

检查前后复用 StableCapture 和不可变内容存储，等待所属后台进程结束，保存 Run 保留引用。报告绑定 snapshot_id、文件树摘要、采集配置摘要和 Run 配置摘要；原始报告通过 Invocation.structured_result 保存，阶段详情记录服务校验后的报告与进程收据。

原生 ProviderStrategy 和 ToolStrategy 均可生成 VerificationReport。工具策略的结构化响应确认也保存为公开工具消息，保持原生消息组完整；它不伪装成一次操作系统工具执行。实际文件读取会补充报告依赖，广泛搜索和命令执行采用保守失效范围。模型没有直接文件或进程证据时，不能仅凭口头结论把变更判为通过或启动自动修复。

requires_process=true 的通过结论必须引用当前 Run、代次和子调用拥有的实际 Process，且退出码为 0、正常完成；未知、缺失、失败或其他调用的收据都不能支持成功。完整输出仍通过 Process 的 Artifact 链接读取。

测试生成、lint 改写或修复改变相关输入时，旧报告标记 stale，重新派发失败或受影响的检查。未受影响的文件审查可以复用原绑定快照；涉及任意命令的报告在文件树变化后保守重跑。连续无法取得稳定输入的检查有独立有界停止条件，不形成无限循环。

## 修复与暂停

自动修复最多三次，也可把 max_repairs 设置为 0–2。修复阶段保留主模型和运行权限，但只开放受控文件读写、只读 Git 和提问，排除 Shell、网络、工作流与再次委派。允许写入的精确文件集合来自执行前后实际差异，服务在每次写入时强制检查；内容摘要前置条件继续生效。

扩大文件范围需要新的明确任务或决策，不因测试报告建议就暗中扩展。没有原始修改集合、缺少验证前提、达到修复次数或文件持续变化时，保存失败原因并通过持久问题暂停。用户接受带未完成项结束后，沿同一检查点生成最终答复；不会重置修复计数或再次执行已完成命令。

PhaseSummary 使用 generation 区分引导代次，iteration 区分该代次的验证/修复轮次；旧记录 generation 可以未知。检查阶段 completed 表示调度结束，具体每项的 passed/failed/blocked/skipped 与 stale 必须分别读取。最终答复只读汇总，不能在验证结束后又悄悄改写代码。

本机 Shell 继续要求父子 Agent 均具有 full 上限且逐命令审批；workspace_full 不被普通审批扩大。隔离执行继续使用已配置 Linux 容器，环境缺失时不退回本机。当前验证使用真实 Windows 进程和模拟模型响应；真实 Provider、容器引擎与其他操作系统验收单独记录。

框架结构已通过 docs-langchain/reference-langchain MCP 核对，采用官方 [Evaluator-optimizer](https://docs.langchain.com/oss/python/langgraph/workflows-agents#evaluator-optimizer)、StateGraph 条件边、Send 和 create_agent 结构化输出，没有另写 Agent 循环。
