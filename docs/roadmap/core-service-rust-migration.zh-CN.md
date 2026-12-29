---
status: current
reviewed: 2026-12-29
---

# 发布核对与回退

[English](core-service-rust-migration.md) · [使用手册](../README.zh-CN.md)

用这份清单判断一个版本能否替换另一个版本。[架构说明](../architecture/core-service-rust.zh-CN.md)介绍当前服务，[验证记录](../verification/rust-port.zh-CN.md)区分已测场景、受限组合和剩余工作。软件构建成功不会自动切换数据库。

## 先判断这次改变了什么

| 风险 | 先检查 | 需要保留的依据 |
| --- | --- | --- |
| 客户端和服务无法互认 | [接口和事件](../reference/api/api-reference.zh-CN.md)、服务能力声明、实际打包文件 | 两端版本、契约差异、可重现的调用与响应 |
| 工具集、验收或恢复行为改变 | 在隔离资料中比较[标准](../architecture/standard.zh-CN.md)、[极简](../architecture/minimal.zh-CN.md)及 [Goal](../architecture/verification.zh-CN.md) | 原请求、有效策略、操作归属、检查点、真实副作用和未决结果 |
| 历史资料或凭据需要转换 | 区分[原生备份](../guides/native-recovery.zh-CN.md)和[历史库导入](../guides/profile-migration.zh-CN.md) | 原库、匹配的程序、已核实的备份与绑定状态 |

按影响范围选择下面的检查。完整发布还要核实[桌面包](../guides/studio-development.zh-CN.md#分发前的核对)、[性能目标](#怎样做性能对比)及[回退条件](#正式切换之前)。

## A 到 I 各阶段的实现与检查

| 阶段 | 当前实现 | 验收依据 | 未通过时 |
| --- | --- | --- | --- |
| A · 对外行为 | [封存清单](../../evals/scenarios/core-service-v1.json)和[差异核对](../../tooling/development/service-inventory.mjs) | 比较路由、参数、结构、事件和客户端绑定，逐项审查变化。 | 暂停发布，保留最近验证过的配套产物。 |
| B · 服务与存储 | [API](../../adapters/api/native/)、[存储](../../adapters/storage/native/)和[调度](../../core/scheduler/) | 重复请求幂等。过期写入、失效租约及冲突写入方不能发布结果。 | 停止受影响的服务，保留日志。 |
| C · 模型 | [模型接口](../../core/models/)和[适配器](../../adapters/models/native/) | 本机端点覆盖流式、工具、用量、拒绝和取消。真实接入另测。 | 保留原有服务商设置，重发前核对未知结果。 |
| D · 操作 | [权限](../../core/security/native/)、[隔离](../../adapters/sandbox/native/)和[浏览器](../../adapters/browser/native/) | 拒绝未授权路径、已变化输入和不匹配审批。子进程和预览都有明确归属。 | 暂停新任务，结算已发出的操作，撤销受影响授权。 |
| E · 运行时 | [执行游标](../../core/runtime/)和[上下文](../../core/context/native/) | 中断后接续工具步骤，不能重复原操作。核对隔离和最终答复边界。 | 保留原检查点与任务模式。 |
| F · 验收 | [判定](../../core/verification/native/)和[复核宿主](../../apps/server/src/review.rs) | 只复用有效观察，保留失败、受阻与失效的区别。极简模式自主收尾。 | 保留原始报告，只在授权内补缺失证据。 |
| G · 协调 | [工单](../../adapters/storage/native/src/hyper/)、[委派](../../core/delegation/native/)和[工作流](../../core/workflows/native/) | 对话、澄清、派工、接管、交接和取消都能核对归属。 | 暂停新派工，核对受影响工单。 |
| H · 资料 | [迁移工具](../../tooling/migration/native/)和[历史布局](../../adapters/storage/history-rs/) | 核对停用副本、单独导入、比对只读预览并演练回退。 | 保留原文件，遵循已记录的恢复步骤。 |
| I · 发布 | [装配](../../tooling/packaging/)和[进程监督](../../apps/supervisor/) | 核对实际 Windows 产物、应用启动、检查点、并发请求和正常退出。 | 仅通过有效绑定恢复到验证过的程序和配套资料。 |

## 怎样做性能对比

对照应使用同一台主机、相同超时、样本版本、权限和执行限制，运行[同一负载](../verification/workloads.zh-CN.md)。要得出性能提升结论，应交替执行至少三对样本。保留失败记录，取各轮指标的中位数。历史结果只作参照。

| 指标 | 早期 Windows 参考值 | 目标 |
| --- | ---: | ---: |
| 24 并发耗时 | 41.25 秒 | ≤ 30 秒 |
| 写入队列等待 P95 | 859.21 毫秒 | ≤ 300 毫秒 |
| 工单领取 P95 | 971.19 毫秒 | ≤ 400 毫秒 |
| 服务工作集峰值 | 403.86 MiB | ≤ 200 MiB |
| 释放后的服务工作集 | 341.09 MiB | ≤ 150 MiB |
| 双窗口展开 P95 | 61.7 毫秒 | ≤ 60 毫秒 |
| 双窗口详情读取 P95 | 154.5 毫秒 | ≤ 100 毫秒 |

1. 用 `npm run eval:load` 启动两个目标，各 14 张工单。必须达到 24 个运行、10 个并发模型请求，完成全部 28 张工单。核对 142 次本地请求、每个目标一条最终通知。业务和进程时限保持 120 秒和 200 秒。
2. `npm run eval:load -- --endurance` 共 40 轮，每轮 10 张工单，第 20 轮后重启。检查资源释放、数据库完整性、外键、堆分配、工作集、句柄和线程。另行延后的 24 小时回放需显式使用 `--day`。
3. 用 `npm run eval:load -- --studio` 核对双窗口与后台任务，内存统计包含浏览器进程树。驱动使用屏幕外窗口，另按[桌面步骤](../verification/README.zh-CN.md#验证真实桌面)复查前台交互。
4. [真实任务](../verification/results.zh-CN.md)与受控压力测试分别统计。每种模式使用独立空工作区和新会话。[核对指标](../verification/metrics.zh-CN.md)时保留模型、权限、耗时、用量、工具结果、补修、验收和独立产物检查。缺失用量标为未知。

## 正式切换之前

1. **停服核对。** 记录两个版本的构建身份、资料摘要与已验证的回退路径。确认没有结果未明的外部操作。合并代码不会切换资料目录。
2. **按场景操作。** 已经是原生库时按[备份和恢复](../guides/native-recovery.zh-CN.md)执行。绑定历史库时，先做只读比对，再按[切换与回退](../guides/profile-cutover.zh-CN.md)启用唯一写入方。
3. **观察再决定。** 核对工作区、会话、检查点和模型绑定。历史库切换后，自动回退取决于有效绑定、观察期和可以证实的零写入、零外部效果。结束观察会永久关闭自动回退。

遇到不确定的写入或外部效果时，停止推进，保留现场并按[恢复指南](../guides/recovery.zh-CN.md)核对。

[范围决策](decisions.zh-CN.md) · [稳定性测量](../verification/stability.zh-CN.md)
