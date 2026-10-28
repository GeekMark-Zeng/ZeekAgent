---
status: expired
reviewed: 2026-10-16
---

# 开发任务与安全模式切换（当前契约）

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

当前采用[通用工作 Agent](../../implementation/core-service/generic-work-agents.md)，删除固定子角色和同步委派，保留以下安全模式交接接口。本页说明已确认的接口契约；整体产品规则见[最终设计](../../design/architecture/build-modes.md)。2026-10-12 更新：当前任务切换成功后，同一会话的后续任务继承目标模式；工作区权限保持独立。

## 当前任务切换

`POST /api/v1/runs/{run_id}/switch-mode`，操作 `switchRunMode`，必须提供源 Run 的 `If-Match` 和稳定 `Idempotency-Key`。

请求体包含 `expected_version`、`expected_generation`、`target_mode`；目标只接受 `ultrabuild` 或 `deepbuild`。返回202和 `ModeSwitch`，不代表切换已经完成。重试相同动作保留同一请求键，不通过 PATCH session 冒充当前任务转换。

`GET /api/v1/runs/{run_id}/mode-switch`，操作 `getRunModeSwitch`，返回最近的 `ModeSwitch` 或 null。状态包括 preparing、draining、waiting_processes、waiting_input、waiting_approval、recovery_required、completed、failed。只有 completed 且具有 target_run_id 时，客户端才打开新的冻结执行段。

交接保留同一 development_id；提交目标执行段时，在同一事务把会话 mode 更新为 target_mode，并发布会话 configuration.changed 事件。准备、等待、失败和回滚不改变会话选择；用户和项目默认不变。已接受的排队 Run 保留冻结模式。源 Run 尚在排队时也会保存新选择，同时保留其他执行持有的会话 active_run_id。命令不会因切换被默认强停；pending_process_ids 对应现有 Process 查询与显式停止入口。待回答问题、待审批操作和未知效果分别展示，不能因为请求切换就视为解决。提交后的 target_run_id 是唯一续行目标，旧 Run 不能恢复写入权。

## 新任务与继续任务

`GET /api/v1/sessions/{session_id}/developments`，操作 `listSessionDevelopments`，返回 `DevelopmentPage.items`。每条记录包含任务目标、状态、修订号、当前模式、有效 Run 和执行版本。

`Development.module_pipeline` 为该目标的模块协作状态；未注册时为 null。注册后包含模块及验证合同、固定负责人、交付版本、检查和共享修复预算，安全切换沿用同一状态。Build 只继续已有计划中的只读验证及受原归属约束的主 Agent 工作，不通过切换重新分配文件或重置预算。详情见[模块验证实现](../../implementation/core-service/module-verification.md)。

`TurnCreate.development_action` 为 auto、new 或 continue，默认 auto；明确继续时同时传 development_id。任务引用必须属于当前会话。引导、恢复和模式切换继续原任务；明确独立目标可以建立新任务。客户端在输入框下方提供可纠正入口，不要求每条消息先回答任务分类问题。

`POST /api/v1/developments/{development_id}/abandon`，操作 `abandonDevelopment`，请求体为JSON空对象 `{}`；If-Match 对应任务 revision，另需 Idempotency-Key。只有相关执行与副作用已收束才允许放弃，成功返回 Development 和 ETag。历史文件归属不会删除，也不会自动停止未知命令。

## 模式默认

2026-10-12 默认规则更新：没有显式配置时，新会话使用 DeepBuild。`ServiceSettings.default_agent` 返回生效的新会话默认模式；`SettingsPatch.default_agent` 省略时保留当前配置，null 表示恢复内置 DeepBuild。项目的显式 default_agent 高于用户默认，已有会话选择和已接受 Run 不受设置修改影响。首次对话省略 mode 可直接使用后端生效默认，无需先选择模式。内部工作流种子仍可记录空 mode，不强迫独立工作流选择开发协作模式。

模式菜单只保留当前选择：没有切换则后续任务沿用；切换成功后后续任务沿用新模式，无需独立的后续任务入口。无活动任务时通过 PATCH session 更新选择；活动任务通过上述安全交接更新。新会话默认在设置页通过 PATCH service settings 修改，模式菜单中的本次选择不偷偷覆盖全局默认。TurnCreate 的显式 mode 仍是单次准入覆盖，不自动改写会话选择；省略 mode 时使用会话当前选择。旧 build／builtin:build 已删除。自定义 Agent 名称仍按当前资源解析；已接受的当前格式 Run 保持冻结配置。

`Run.mode` 展示当前冻结模式，development_id 标识所属任务，handoff_source_run_id 标识安全交接来源；字段按当前契约投影。不要以 session.mode 代替活动 Run 的模式。

`Run.prior_elapsed_ms` 为交接前各执行段累计的活动耗时，新执行段的初值为0。界面展示 `prior_elapsed_ms + elapsed_ms`，切换后继续累计；`elapsed_ms` 仍只计当前执行段，不能把累计展示值重新计入运行预算。

`Limits.subagents_per_run` 是唯一的子 Agent 并发设置，默认5。实现、分析及验证任务共享该额度，主 Agent 另计；不再额外取另一个 Build 上限的最小值。

机器契约见[OpenAPI](../../../reference/api/openapi/openapi.yaml)及[内聚 JSON](../../../reference/api/openapi/openapi.json)。真实性能尚须使用相同任务、模型、推理设置、代码起点和验收标准对照；接口与机制测试不能证明提速幅度。

发布前清理规则见[兼容代码清理](../../history/core-service/features/pre-release-cleanup.md)。
