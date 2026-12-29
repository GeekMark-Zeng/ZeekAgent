---
status: current
reviewed: 2026-12-29
---

# 怎样比较两次开发任务

[English](metrics.md) · [使用手册](../README.zh-CN.md)

同一份程序可以通过外部检查，同时缺少正式验收所需的证据。比较时把**实际交付、执行过程、正式结论**分开记录。先看行为和限制，再比较耗时与用量。

## 读懂一组真实数字

[多仓库存实测](stock-closure.zh-CN.md)中，Astra Goal 自测 14/14，独立命令行检查 35/35，正式验收从 24/28 变成 28/28。三个分母对应不同问题。

| 想知道什么 | 看什么 | 结论边界 |
| --- | --- | --- |
| 作者验证了什么 | 项目自带测试及运行回执 | 检查用例是否真的覆盖原文边界 |
| 交付物能否工作 | 隔离副本上的外部行为测试、故障测试、文档和基准 | 这些检查只覆盖实际执行过的场景 |
| 服务能否确认完成 | 首次正式判定、当前判定和未满足的原文要求 | 补修、独立复核与后续离线回放分别记录 |
| 有没有人工介入 | 新增引导、手动重试、审批和设置变更 | 把第一次失败的样本也保留下来 |

同轮 Sol 自测和外部行为检查也都通过，实模仍为 27/28。服务无法绑定跨进程证据。修复后的受控回放得到 28/28，只证明了该复现路径。极简模式自主收尾时没有强制复核，正式结果应标记为“不适用”。[如何选择执行模式](../architecture/execution.zh-CN.md)

## 设计同题对照

1. 固定代码版本、实际模型、执行模式、工作区权限和测试条件，明确本轮唯一想改变的因素。每组使用独立空工作区与新会话。
2. 保留原文，只替换必要的工作区名。记录程序第一次可用、自动补修、受阻或最终答复的时间。未交付的样本单列。
3. 固定原件摘要，在隔离副本运行同一组检查。区分作品自带基准和统一负载，核对种子、工作量、冲突比例、事务边界和计时区间。
4. 汇报次数、失败项与各次结果。单次观测无法估算长期成功率。不同模型加不同模式的对照也无法分离两个因素的影响。

| 准备材料 | 命令或文件 | 是否调用服务商 |
| --- | --- | --- |
| [会议室原题](../../evals/scenarios/booking.json) | `npm run eval:room -- --direct` | 仅打印直接会话提示词 |
| 指定子目录的容量分配场景 | `npm run eval:room -- sundial-0123a` | 仅打印另一条派工提示词 |
| [库存原题](../../evals/scenarios/stock.json) | 读取场景与派工前缀 | 仅读取文件 |
| [六个小型项目](../../evals/runners/coding.mjs) | `node evals/runners/coding.mjs list` | 只列清单 |

真实提交或显式执行 `coding.mjs run` 可能产生费用。后者需要回环地址、模型引用、全新目录、版本标签、测试条件和新输出文件。[原生评分程序](../../evals/native/src/grade.rs)在只读 Windows 沙箱中检查，记录受保护文件变化、缺失结果和取消未确认等情况。`compare` 要求两份报告完整，且模型、条件和测试组合一致。

## 读取一条运行记录

在仓库根目录执行。将两个占位值换成获准查看的本地评测数据库文件和运行标识。使用支持内置 `node:sqlite` 的 Node.js。

~~~powershell
node --experimental-sqlite evals/runners/metrics.mjs --database "<database-file>" --run-id "<run-id>"
~~~

[导出程序](../../evals/runners/metrics.mjs)只读访问指定运行，输出 `zeek.evaluation/1`。该运行内的子调用已计入。若需比较完整的 HyperAgent 委托，另列协调端与各工单，防止重复累计。

| 指标 | 读法 |
| --- | --- |
| `harness_mode`、`current_formal.strategy` | 区分标准与极简。Goal 使用标准执行，另有验收策略。缺少判定时回看任务设置 |
| `active_elapsed_ms` | 服务记录的活跃时长。用户从发送到收到协调总结的墙钟时间另计 |
| `time_excluding_model_wait` | 估算扣除首个输出前等待的时长，只扣没有其他工作重叠的部分。先看 `coverage_complete` |
| `tool_attempts`、`processes` | 按所有已记尝试列成功数与总数。进程需正常完成且退出码为零。负向探针的非零退出要说明原因 |
| `tool_argument_rejections` | 参数无效可能在执行前就被拒绝。已记录的一次失败只统计一次，不能推断文件被修改或进程已启动 |
| `first_formal_pass`、`current_formal` | 分别看首次正式判定和当前代次。字段为空时先查是否启用验收、判定有无完成 |
| `steer_inputs` | 记录运行中追加的引导次数。审批与手动重试另行核对 |

[等待时间算法](../../evals/scoring/elapsed.mjs)先合并重叠区间。例如两次等待分别在第 0–4 秒、第 2–5 秒，期间工具在第 3–4 秒工作。等待并集为 5 秒，至多扣除 4 秒。观察不到的时段保留在估算内。

## 为什么上下文大小和用量不同

[上下文视图](../architecture/context.zh-CN.md)描述下一次请求能看到什么。`requests.input_estimates` 估计系统指令、对话和工具等部分的大小。多轮调用可能多次发送同一部分，服务商用量则要逐次相加。

- 先查 `tokens` 中各项的 `complete` 和 `unknown_attempts`。缺失时 `known_sum` 只代表已知部分。输出中的估算无法证明账单金额。
- `cache_read_fraction` 等于缓存读取总量除以输入总量。要求所有请求均有服务商实报、非估算的完整计数，输入大于零且缓存读取不超过输入。缺值时保留未知。
- 库存 Goal 的输入 316,295 已含缓存读取 242,646，命中率 76.72%。加上输出 23,068，共 339,363 Token。跨请求计算时先合计再相除。[计数实现](../../evals/scoring/requests.mjs)

## 附上外部检查

可加 `--independent-checks "<file.json>"`。文件须为 UTF-8、最多 64 KiB，格式为 `zeek.independent-checks/1`，与当前正式复核的运行标识、代次、快照摘要一致。每份提供 1–256 个不同标识的检查项。缺少对应复核时，请单独记录外部结果。

[检查项契约](../../evals/scoring/observations.mjs)允许 `passed`、`failed`、`unknown`。仅失败项可以给出具体归因。附加观察不会写回服务，也不会改变正式结论。

[验证入口](README.zh-CN.md) · [服务负载与桌面延迟](workloads.zh-CN.md) · [验收证据](../architecture/evidence.zh-CN.md)
