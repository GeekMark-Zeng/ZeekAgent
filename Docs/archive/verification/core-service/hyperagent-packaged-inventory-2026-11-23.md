---
status: historical
reviewed: 2026-11-23
---

# HyperAgent 最终 Windows 包同题对照

在构建 `12c8f57f` 的 Windows x64 客户端上，对照普通会话与 HyperAgent 的普通、Goal 两种策略。四组各运行两次，共八份交付。八份均通过工作区外的四项评分和工作区的正式验收。Goal 各增加一次独立 Chromium 复核，四份普通样本则由主任务提交自己的浏览器证据。[库存种子与外部评分](../../../../CoreService/tests/runtime/hyperagent_inventory_replay.py) · [验收断言](../../../../CoreService/tests/runtime/test_hyperagent_strategy_replay.py)

## 实验条件

每个样本分别启动同一个 `zeekagent-studio.exe`，使用全新的客户端配置、用户目录、数据库和项目。测试通过客户端自有服务的公开 HTTP 接口提交唯一一条原话 `Fix imports in Harbor. Save stock across reloads.`。任务期间没有追加消息。所选工作区权限、文件内容、模型配置和判据在四组间相同。所有模型响应由本机固定服务提供。

第一轮依次运行普通会话普通、HyperAgent 普通、HyperAgent Goal、普通会话 Goal。第二轮顺序完全相反。端到端计时从提交输入开始，普通会话测到正式交付，HyperAgent 测到总体目标结案。记录器通过正式 SSE 状态流接收变化后读取权威状态。工作区净耗时取原生 Run 的活动时间，扣除未与工具工作重叠的模型首输出等待。八份样本的等待观测均完整。应用启动和事后评分另计。同期同机还在运行全天回放。[净耗时算法](../../../../CoreService/src/modules/storage/internal/application/evaluation_wait_time.py)

## 结果

下表斜线左、右分别是正序轮次和逆序轮次。工具成功数和独立复核数按每份交付统计。

| 入口及策略 | 首次受理（ms） | 端到端（s） | 工作区净耗时（s） | 工作区模型请求 | 工具成功／尝试 | 独立浏览器复核 |
|---|---:|---:|---:|---:|---:|---:|
| 普通会话 · 普通 | 125 / 141 | 12.844 / 12.750 | 11.907 / 11.780 | 7 | 4 / 5 | 0 |
| HyperAgent · 普通 | 47 / 47 | 13.547 / 13.641 | 11.328 / 11.434 | 7 | 4 / 5 | 0 |
| 普通会话 · Goal | 125 / 156 | 15.704 / 15.984 | 14.606 / 14.753 | 10 | 5 / 6 | 1 |
| HyperAgent · Goal | 63 / 47 | 17.156 / 17.750 | 14.419 / 14.924 | 10 | 5 / 6 | 1 |

每个样本先在原页面复现导入丢失已有库存的缺陷。随后工作区读取源码、按原文件摘要写入一次修复，再实际导入并刷新。普通与 Goal 的原始工具成功率分别为 80.0% 和 83.3%，各自唯一一次失败均来自修复前预定的坏例。独立读回 20 份浏览器进程回执后，核对到八份坏例、八份修复后通过、四份 Goal 独立通过。每份成功回执都含有导入与刷新两条通过断言。八份交付的参数拒绝次数、重复 Run 和重复写入均为零。

外部评分分别检查保留已有记录与零库存、按已有 ID 更新且顺序稳定、重开后保留数量、非法整批输入保持原存储。原项目四项全失败，八份交付四项全通过。HyperAgent 的每份交付另有一次形成计划、一次接受派工及一条正式结案通知。四组修复由同一固定响应给出，这次样本衡量的是执行流程和证据完整性。真实模型独立发现缺陷与生成修复的质量仍需另行采样。

## 模型请求与用量

每份普通样本收到八次 HTTP 模型请求，每份 Goal 样本收到十一次，包含会话命名或协调规划。两轮一共 76 次，本机模型服务逐次观测到的最大输出值均为 128,000 Token，配置的上下文窗口为 1,050,000。普通会话每轮的模型请求体合计为普通 662,638 字节、Goal 826,030 字节；HyperAgent 分别为 673,750 和 837,676 字节。这些是实际 HTTP 请求体长度。

本轮对外付费请求为零。固定传输只在部分响应中附带样本用量，普通工作区七次模型尝试中六次缺失，已知小计 5 Token；Goal 十次中八次缺失，已知小计 10 Token。完整的实际模型 Token 总数和计费成本无法由这些小计或传输字节换算。[原生指标导出](../../../../CoreService/tools/export_run_metrics.py)

开发回放先前沿用了通用测试模型的 128 Token 配置，新的请求断言复现了这个差异。开发与打包回放现共用库存测试的模型配置。两种入口仍共用同一套正式验收和外部评分。

## 复现与证据

在 Windows 的 `CoreService` 目录运行。将示例中的应用路径改为本机实际打包位置。

```powershell
$env:ZEEK_HYPER_COMPARE = '1'
$env:ZEEK_HYPER_COMPARE_STUDIO = 'C:\path\to\win-unpacked\zeekagent-studio.exe'
.\.venv\Scripts\python.exe -m pytest -q tests/runtime/test_hyperagent_strategy_replay.py::test_same_inventory_repair_uses_the_selected_native_policy
```

每份 `comparison.json` 记录应用指纹、两份种子摘要、提示词摘要、模型与工具次数及评分。八份样本使用同一个 ASAR，SHA-256 为 `e7fad638968a5b3f731d1988e814d793fb7d5c442e322fb395b9fad738185609`。20 份原始报告的字节长度与内容摘要均已对照产物记录核验；报告中的浏览器宿主指纹均为 `f3bb04c2390af23e962578f94d8ea2398404ef2d0accbcfaf1dc6b9e13a2a914`。汇总位于本机 `.dev/core-service/reports/hyperagent-inventory-package-20261123/summary.json`。[打包客户端启动与状态观测](../../../../CoreService/tests/runtime/hyperagent_packaged_inventory.py)
