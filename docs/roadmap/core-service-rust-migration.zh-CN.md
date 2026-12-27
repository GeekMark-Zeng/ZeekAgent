---
status: current
reviewed: 2026-12-27
---

# 发布核对与回退

[English](core-service-rust-migration.md) · [使用手册](../README.zh-CN.md)

用这份清单判断一个版本能否替换另一个版本。[架构说明](../architecture/core-service-rust.zh-CN.md)介绍当前服务，[验证记录](../verification/rust-port.zh-CN.md)区分已测场景、受限组合和剩余工作。软件构建成功不会自动切换数据库。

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

对照应使用同一台主机、相同超时、样本版本、权限和执行限制，运行[同一负载](../verification/README.zh-CN.md)。要得出性能提升结论，应交替执行至少三对样本。保留失败记录，取各轮指标的中位数。历史结果只作参照。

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
3. 用 `npm run eval:load -- --studio` 检查打包后的桌面端，同时核对前台响应和后台任务。说明内存开销时计入浏览器进程树。
4. [真实任务](../verification/results.zh-CN.md)与受控压力测试分别统计。每种模式使用独立空工作区和新会话。记录模型、权限、耗时、用量、工具结果、返修、验收和独立产物检查。未知用量不能记成零。

## 正式切换之前

记录两个版本的构建身份、当前资料摘要与已验证的回退路径。任一版本启动前先检查外部结果未明的操作。切换后核对工作区、会话、检查点和模型绑定。合并代码不会切换资料目录。数据操作按[离线恢复指南](../guides/recovery.zh-CN.md)执行。

[范围决策](decisions.zh-CN.md) · [稳定性测量](../verification/stability.zh-CN.md)
