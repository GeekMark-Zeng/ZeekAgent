---
status: current
reviewed: 2026-12-19
---

# 怎样判断验收是否通过

[English](verification.md) · [使用手册](../README.zh-CN.md)

| 状态 | 能说明什么 |
| --- | --- |
| 执行结束 | 本次运行已经返回，仍需单独核对交付结果 |
| 通过 | 当前输入上有符合要求的证据 |
| 失败 | 可复现的观察与要求矛盾 |
| 受阻 | 缺少证据或获准的前置条件 |

### 追踪一条要求

1. 保留原文，明确负责人和具体结果。一条复合要求可以关联多份观察。缺失的段落要保留位置。
2. 每项结论关联自己读到的原文或真实执行断言。只读委托有明确检查时同样需要证据。行为要求须实际执行。
3. 命令行重启验证要在命名测试中重新启动真实入口。对未限定成功操作的同键幂等要求，区分成功重试、业务拒绝与临时存储故障。重复引用同一断言只计一次。
4. 输入、归属、范围、环境和捕获策略均匹配时才可复用回执。改动后补查失效项。要求独立复核的部分仍由独立角色核验。
5. 交付时说明通过项、仍未核实的内容及查看实际结果的入口。

[命令行证据](../../core/verification/cli_transaction_evidence.py)同时核对测试源码、通过记录、实际程序入口和本次只读快照。命令构造函数可在固定前缀之后遍历 `**options`，每轮只追加一个列表。循环改写入口、重绑或泄漏参数列表、提前返回或缺失测试记录时，不能凭这个构造函数证明程序已启动。

### 耗时基准

让基准可以单独运行。对极简模式识别的测试，`test_sets.quick` 可跳过测量，`test_sets.benchmark` 选择基准。自动补查或补修中，相同的隔离 Python unittest 基准可返回原有成功回执。检查 `reused_measurement` 与 `new_process_started`。确需新样本时使用 `remeasure=true`。混合执行、输入变化、失败回执和独立复核保留各自的执行路径。

### 起始目录与操作范围

[初始快照](../../adapters/engines/langgraph/verification/verification_delta.py)区分两种情况。`empty_captured_subtrees` 表示目录存在且没有捕获到子项。`absent_from_capture` 表示没有捕获到该路径或后代。仅向有对应子树授权的复核者提供，要求捕获策略一致。续跑从原始快照重新计算。缺少路径不能证明磁盘上没有文件，也不能证明原创性。

[操作统计](../../adapters/storage/internal/application/verification_history.py)允许一次写入顺带创建其直属路径上的父目录。仍须有目标文件本身的记录。工作区根目录 Shell、未知效果、跨副本记录和越界输入都不能获得完整范围统计。统计不能代替执行证据或独立复核。

### 对话中的进展

[阶段消息](../../adapters/storage/internal/persistence/hyperagent/milestones.py)来自已保存的阶段变化。服务核对当前派工归属，在每个运行代次首次满足核验、补查或修正条件时发送对应数量。通知本身不能作为通过证据。工作区主动汇报和正式交付分别处理。

[实测示例](../verification/results.zh-CN.md) · [验收逻辑](../../core/verification/outcome_coverage.py)
