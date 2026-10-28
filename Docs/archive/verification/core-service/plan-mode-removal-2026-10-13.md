---
status: expired
reviewed: 2026-10-13
---

# Plan 模式完整移除与验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本轮按用户要求删除独立 Plan 模式，不保留改名入口、隐藏子 Agent 或旧数据兼容分支。当前行为以[Agent 执行流程](../../implementation/core-service/agent-execution.md)和[模式设计](../../design/architecture/build-modes.md)为准；公开契约变更记录于 [rc.83](../../reference/api/breaking-changes.md)。

## 删除范围

- 客户端：模式菜单、默认模式选项、`/plan` 命令、计划结果卡片、卡片专用文件回执读取、消息锚点、样式及翻译。普通回复、运行耗时和通用工具记录保留。
- 核心：内置 Plan 主 Agent 和提示、独立 planner／plan_done 节点、专用规划工具范围和专家派发、计划执行阶段、完成检查点状态及专用时间边界。
- 权限与输入：`policy_mode`、`plan_write_exception`、`.plan/` 写入特例、Plan 文本专用写工具输入；统一使用当前文件工具和权限交集。
- 协议：删除意图 `plan`、`needs_plan`、命令 `plan` 及阶段 `plan`，同步 YAML／JSON 契约、客户端生成类型与请求校验器。保留普通用户自定义 Agent 和技能／插件安装的 InstallationPlan。

此前不存在独立内置 planner 子 Agent；已同时删除内部规划阶段调用子 Agent 的专用路径。架构师、研究员等通用角色仍可按各模式允许列表参与普通任务。剩余内置角色为两个主 Agent 和六个子 Agent。

## 保留的边界

Build 与 UltraBuild 在正常模型循环中组织必要步骤。只讨论设计的请求使用 question 意图，并明确要求主 Agent 遵守用户范围。自然语言范围声明不代替安全边界：需要强制禁止写入时使用只读权限。验证、有界修复、任务内文件归属、精确审批、模式安全交接及持久恢复机制继续存在。

## 开发数据

删除冻结字段和检查点状态后，仅支持 `current-4`。经用户确认保留原数据目录备份并初始化空开发数据库；没有迁移或自动删除旧数据的代码。此次新数据库启动完成、`quick_check=ok`、会话数为 0、文件大小 983,040 字节。服务商和会话配置需要重新填写，不能将旧检查点直接放入新目录继续运行。

备份保留在本机应用数据目录 `dev.zeekagent.studio` 下的 `core-dev-backup-before-plan-removal-*`；这些文件在仓库之外，不进入 Git。备份过程中另保留了原路径剩余文件，没有覆盖先前备份。

## 验证记录

新增模式目录、普通讨论图和 `.plan/` 权限用例先在旧代码失败，再在当前实现通过。前端模式测试同样先失败后通过。实际模型输出质量不由这些模拟模型测试保证；本轮未调用真实供应商执行任务。

- 后端受影响模块：API／应用／配置／持久化／契约 218 项，运行图／权限／委派／文件／恢复 206 项通过，共 424 项；另 1 项宿主符号链接权限用例因环境限制跳过。首轮失败来自旧 Plan 断言、已删除 Agent 的覆盖夹具及未提供意图响应的测试服务，修正后仅重跑失败项，未重跑整批。
- 前端相关 8 个文件 81 项通过，包含仅有两个内置模式、默认模式、会话时间线和设置。Node 契约 6 项、契约漂移检查、中文 842 项文案检查与 TypeScript／Vite 构建通过。
- 未运行 4,000 多项全量服务测试或全量 Rust／前端套件；本轮按实际依赖覆盖修改的图、配置、权限、UI 和契约，保留无关平台与真实供应商验证边界。

- Ruff 检查通过，Mypy 检查 628 个源文件通过。内置服务重新打包完成：4 项验证全部通过；其中角色列表断言更新后仅重跑该项。核对所有 45 个修改／删除的打包源文件及全包模块摘要一致，旧 `runtime/planning.py` 不在包中。未重建 NSIS 安装程序。
- 打包源码指纹为 `f5fcf866309944ec0a336441f8fb712605172e44decab0ccf6d750665c932b63`。当前开发数据库通过源码运行时完整启动和关闭；Sidecar 使用隔离临时数据测试，不向真实模型发送请求。
