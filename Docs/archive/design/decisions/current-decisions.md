---
status: expired
reviewed: 2026-10-18
---

# 当前决策与历史方案替代关系

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

本页把原D01–D74台账和之后讨论连到当前实现，帮助读者判断哪项决定仍有效、哪项已被用户后续选择替代。原问题、答案与编号保留在[原始决策台账](original-decisions.md)，不把当时的已确认答案改写成今日答案；本页的主题分组不是新增用户答复或伪造D编号。

当前能力见[核心能力](../../overview/current-capabilities.md)，实现和验证分别看[当前架构](../architecture/system.md)与[验收导航](../../verification/README.md)。文档复核日期不表示本轮重新执行过所有平台、模型或供应商验证。

## 原Dxx如何读取

| 原决定 | 当前状态 | 现行规则及依据 |
|---|---|---|
| D01、D06：统一本机服务与共享SQLite | 基本继续有效 | 一个服务管理多个工作区/会话，单会话唯一主协调执行；数据库归当前服务数据目录，不是每个项目各建一库。 |
| D02：wheel + uv交付 | 保留并补充桌面组合 | 独立Python服务仍可安装；Studio还提供可选内置Python/Sidecar装配。构建成功不等于全部平台发布验收。 |
| D03、D07、D28：权限与隔离 | 后端已补充 | 受信任本机、Windows原生受控隔离及可选本机Linux容器并存；Host/Origin、实际目标授权和不可隐式回退规则继续生效，见[技术栈](../architecture/technical-stack.md)。 |
| D04、D08、D20、D63–D74中私有副本/审核apply流程 | 已被后续直接工作区决定替代 | 注册工作区直接读写，保留快照、差异、摘要冲突和明确Git写入；不创建旧会话隔离worktree，不保留审核副本应用到原目录的退役流程。相关原决策中不冲突的恢复/用户修改保护原则仍保留。 |
| D05、D11：规划和适用验证 | 规划机制简化，验证继续 | 删除 Plan 模式、planner 节点、专用委派和计划目录权限例外；讨论／设计请求在普通会话内遵守用户范围。按变化、任务与项目规则验证，不强制每个任务运行无关检查。 |
| D09：模式下一轮生效 | 模式切换部分已替代 | 活动Build/UltraBuild可安全交接到新的冻结执行段；不原地更改在途配置。问题、审批、回执、预算和原负责人保留，见[当前模式设计](../architecture/build-modes.md)。 |
| D13、D16：LangGraph/LangChain本体、Skill薄策略 | 继续有效并补充参考路线 | 未引入deepagents SDK；可参考其上下文/异步协作思想。选中Skill须作为实际加载来源进入Agent上下文，不能仅在界面显示标签。 |
| D17：Token优先压缩、用户pin | 部分替代 | Token预算、摘要/近期历史和来源仍保留；用户固定消息功能、接口、专属字段与压缩分支已删除。内部恢复依赖引用不是固定消息功能。 |
| D19：分叉与原执行线恢复 | 历史/图原则保留，文件流程替代 | 分叉继承冻结消息边界而不克隆在途审批或副作用；新会话共享当前工作区，不使用退役的ForkCreate.file_snapshot_ref恢复私有文件副本。 |
| D21、D24、D33：本机入口、公开分享、凭据 | 继续有效 | 本机入口无配对登录；Gist需要实际内容预览和明确发布；凭据为钥匙环支撑密文或环境变量引用，不回显秘密，不加入主口令替代。 |
| D25中旧配置/发现路径 | 部分替代 | 只支持当前Agent、Skill与SDK配置格式；旧Agent model别名、宽松Skill解析和.agent/skills历史发现已删除，具体当前发现规则见[Provider/资源说明](../../../implementation/core-service/provider-runtime.md)与[上下文说明](../../implementation/core-service/context-and-storage.md)。 |
| D27：运行与容量默认 | 当前统一配置继续 | 一个子Agent设置limits.subagents_per_run默认5，主Agent另计；全服务concurrent_model_requests默认10是模型请求容量，不是第二个子Agent设置。运行、超时、保留限制继续存在。 |
| D29、D32：V2范围 | 未因本轮整理宣布实现 | Python/JS工作流code节点、市场、云同步等原后续范围继续追踪；已存在的Shell、Plugin和备份能力不因此删除。microVM另为后续必需需求，见下文。 |
| D35中Alembic升级链 | 已替代 | 应用未正式发布，删除旧软件格式兼容/迁移链及Alembic依赖，直接初始化当前格式。其他现行辅助库以锁文件为准。 |
| D40：硬Token/费用预算后续 | 部分替代 | 用量与估算可展示，并发、单次工具超时和上下文容量受限；2026-10-16 移除 Run 累计活动时限，保留有界重试与无进展检测，不把这些指标当作已交付Token/费用硬预算。 |

原设计里的“待确认/尚未实现”属于设计当日。初始架构、存储/运行契约与技术选择保留在[设计历史](../../history/design/architecture-design.md)，其中旧示例不覆盖现行OpenAPI与源码。

## D74之后的开发模式决定

[协作详细讨论](../discussions/developer-collaboration.md)、[Deep Agents评估](../discussions/deepagents-evaluation.md)与[模式实施演进](../../history/core-service/build-mode-evolution.md)保留讨论、修订及落地经过。当前决定为：

- **有选择地使用多Agent。** UltraBuild寻找有实际收益的独立任务，接口和文件边界清楚时及时并发；微小、单文件或强耦合任务直接实施，不用数字化“复杂度阈值”或Agent数量配额制造额外工作。
- **使用通用工作任务。** 删除六个内置子角色，不创建 builtin:worker；主 Agent 下发分析、实现或验证合同，职责由标题、目标、能力上界和文件范围确定。实现变更保留在私有候选目录，由运行时在明确接受后受控发布。详见[已批准方案](../discussions/adaptive-coding-orchestration.md)和[当前实现](../../implementation/core-service/generic-work-agents.md)。
- **整个任务固定文件负责人。** 归属绑定development_id，不绑定整个会话，也不能靠新Run/重试清除。后续修复回到原task_id；独立新任务收束后可重新分工。跨任务活动占用是另一层保护。
- **运行中允许安全切换。** UltraBuild与Build先停止派发、收束实际效果，再原子转移执行权到新Run；保留任务、进度、问题/审批、用量/耗时和有效证据。未知效果先核对，不重复执行。
- **Ultra → Build → Ultra恢复原负责人。** 主Agent在Build期间临时执行，原developer状态与归属保留；切回时基于当前文件刷新基线，原task_id恢复。无法可靠恢复或明确接管时才永久主接管。
- **默认Build，内部deepbuild。** UI只改名字，默认模式可在设置中修改。会话只有当前模式选择；不切换后续任务继续当前模式，成功切换后继续目标模式，不保留“下一个任务模式”选择器。
- **统一、服务托管的持久任务。** 所有普通任务及检查共用原队列；移除同步角色委派和普遍路线登记。已知命令检查由程序执行，不启动验证模型；需要独立判断时使用通用验证任务。内部等待保存检查点、释放主执行槽，由持久任务事件自动唤醒；定向消息有身份、版本和安全边界，不广播完整上下文或隐式扩大权限。
- **统一子Agent容量。** 原两项子上限合并为一项默认5；所有模型另受全服务默认10请求容量限制。两种范围不能互相混称。
- **任务关系默认自动。** 后台任务划分、归属规则继续；仅关系判断不可靠且影响任务范围时询问用户，不长期显示任务关系选择器。
- **主Agent可执行不冲突命令。** 精确快照命令和有限写回允许并行，任意效果仍需收束写入者。用户授予workspace权限并不解除归属和隔离；普通越界操作可申请具体授权，不能直接永久堵死。
- **按需架构设计与交错验证。** 2026-10-16 确认 architect 明确并行串行、依赖调用和三级验证，达到安全分工条件即停止设计，不为并发增加抽象。模块固定交付后启动独立检查，关联组提前联调，最终核对整体；缺陷回原负责人，共享任务级有界修复预算。见[批准记录](../discussions/ultrabuild-module-verification.md)和[当前实现](../../implementation/core-service/module-verification.md)。
- **协作路线与差量复验必须可检查。** 2026-10-17 的三小时任务实际没有启用架构／developer，另开通用咨询又造成长时间重复审查。新 UltraBuild 明确保存实施路线；同日按用户反馈取消复杂度强制分流，改为主 Agent 按有据可查的并行收益选择，依据不足才咨询 architect，模块路线仍要求真实负责人，简单工作保留快速路径；复验使用前后固定快照差异与原发现，修复阶段不重建一轮无法抵扣正式检查的通用审查。审查不收敛时先整理证据并明确返回未覆盖范围，不重新设置任务总运行时限。见[实测分析及验收](../../verification/core-service/ultrabuild-duration-2026-10-17.md)。

以上是当前规则汇总，完整状态、工具和后端限制见[模式设计](../architecture/build-modes.md)、[并行命令](../../implementation/core-service/concurrent-commands.md)与[实际执行](../../implementation/core-service/agent-execution.md)。

## 存储、交互和项目维护决定

当前数据库格式为 `current-8`，见[格式入口](../../../../CoreService/src/modules/storage/internal/persistence/database_schema.py)。不考虑发布前旧数据/工具版本兼容；不自动迁移非当前数据库。此前用户授权删除旧开发数据的操作是日期限定维护，不是产品自动删数据规则，见[启动与清理记录](../../verification/shared/2026-10-12-service-startup.md)。删除 Plan 时曾经用户确认完整保留备份并初始化 current-4 空开发目录，见[当时验证](../../verification/core-service/plan-mode-removal-2026-10-13.md)；之后的任务约束引入 current-5；2026-10-16 移除累计运行时限的续时字段后改为 current-6。模块流水线在现有开发快照中保存状态。2026-10-18 通用任务的冻结绑定及合同改为 current-7；用户选择独立 current-7 profile，完整保留原 current-6 目录，不迁移旧运行或 Provider。

用户随后明确取消专用 profile 启动方式，授权不备份旧开发库、直接初始化默认 `core-dev` 为 current-7。正常入口使用默认数据目录，测试 profile 仅按需使用；该开发维护授权不改变产品拒绝旧格式和禁止隐式清库的规则。切换和全量回归见[验收记录](../../verification/core-service/current7-default-full-regression-2026-10-18.md)。

流式消息只保留无引用最新持久状态及必要冻结版本，搜索不重复保存正文；历史、恢复、分叉、回放所需引用保留。[current-2实验](../../implementation/core-service/stream-storage.md)中的字节/耗时继续按原环境记录，不能改称本轮current-4或整个模型任务的性能结果。

会话中的工具调用默认折叠成名称/短时间合并摘要；轨迹保留输入、上下文组装、工具调用和Agent回复，按当前Agent切换。上下文与底部Token显示一致跟随Agent；用户气泡只保留时间/复制，分叉放在Agent回复后。固定消息、独立执行详情/Agent任务面板及其专属能力已清理，见[面板与轨迹](../../../implementation/studio-client/panels-and-trace.md)。

源码不再嵌套CoreService/src/zeekagent，逻辑包名仍通过构建映射保持zeekagent。所有正式文档集中根Docs，去重后用一份完整索引；本机日志/报告统一.dev且排除Git，运行时Skill、维护指令和分发许可保留加载位置，见[项目结构](../../../overview/project-structure.md)。

2026-10-18 进一步删除五个旧 Token 配置字段后，冻结配置格式标记为 current-8，API 为 rc.87。不读取、迁移或改写 current-7 的冻结配置与检查点；程序不隐式重置旧目录；用户随后明确要求“不保留原数据”，本轮据此不备份并初始化默认 current-8 空库，正常入口启动验收通过，没有沿用此前 current-7 切换的授权。具体字段及处理见[Token 预算移除](../../implementation/core-service/token-budget-removal.md#配置存储与恢复)。

## 后续必须支持：microVM

2026-10-12用户明确要求后续支持本地microVM级沙箱，现阶段暂缓。没有确定供应项目、版本、平台全集、交付日期或是否替换现有默认后端；候选与工期是调研建议，进入阶段前重新核对并验证。不能标为已实现，也不能因为暂缓把需求取消，见[microVM路线](../../roadmap/microvm-sandbox.md)。

## 可追溯来源

- [原始需求](../requirements/pre-design.md)、[需求ID覆盖](../requirements/requirements-coverage.md)、[最初技术讨论](../../history/design/technical-stack-initial.md)。
- [服务实施记录](../../history/core-service/implementation.md)、[客户端实施记录](../../history/studio-client/implementation.md)、[跨项目时间线](../../history/TIMELINE.md)。
- 关键当前代码：[Agent定义](../../../../CoreService/src/builtin/agents.py)、[任务身份](../../../../CoreService/src/domain/developments.py)、[归属](../../../../CoreService/src/modules/storage/internal/persistence/file_ownership.py)、交接事务（旧引用 `../../../CoreService/src/application/mode_handoff_commit.py`，本次已移除）、原负责人恢复（旧引用 `../../../CoreService/src/runtime/build_mode_transition.py`，本次已移除）。
