---
status: current
reviewed: 2026-12-20
---

# 如何选择验证范围

[English](README.md) · [使用手册](../README.zh-CN.md)

优先执行能覆盖本次变更的最小测试集。修复缺陷时先复现失败。测试数据和日常库分开。

| 改动 | 根目录命令 |
| --- | --- |
| 入口路由 | `npm run test:entry` |
| 桌面组件 | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| 服务行为 | `npm run core:test -- -q tests/api/test_hyperagent_milestones.py` |
| HTTP 契约 | `npm run check:contracts` 和 `npm run test:contracts` |
| 文档 | `npm run test:docs` 和 `npm run check:docs` |
| 桌面发行 | `npm run desktop:pack` 包含 Windows 包检查。再运行 `npm run test:sidecar` 核对隔离、进程监管和 SDK 迁移。 |

### 验证真实桌面

使用临时配置。打开工作区，查看历史任务和差异，切换语言与主题，在窄窗口核对键盘焦点。覆盖拒绝权限、断线、待处理任务和正常退出。准备好桌面运行时后，使用 `npm run test:desktop-live` 运行 Windows 专项测试。 测试包括关闭窗口后 500 毫秒内隐藏、退出过程中再次启动不显示窗口，以及内置服务停机和存储刷新。

### 对比负载

从根目录执行 `npm run eval:load`，在 Windows 本机运行一次离线 24 并发测试。每轮在代码仓库外新建独立的临时目录，退出时自动清理，避免共享 pytest 临时目录的锁和权限影响测试。

执行 `npm run eval:room -- sundial-0123a` 只输出固定任务文本，不发送消息。每次换用新目录，并在桌面端单独确认模型和模式。

- 保持模型、提示词、权限、验收要求、并发数和超时不变。使用独立工作区，单独记录人工干预。
- 离线满载测试使用 `ZEEK_HYPER_SATURATION=1` 和[满载测试文件](../../tests/benchmarks/test_hyperagent_saturation.py)。需要 Windows 和本机 Electron 宿主。
- [事件回放](../../tests/runtime/test_hyperagent_event_replay.py)短测使用 `ZEEK_HYPER_REPLAY=smoke`。需要全天长跑时才选 `24h`。采样原生堆时设置 `ZEEK_HYPER_NATIVE_HEAP=1`。按排空后的批次对比，区分 Python 保留对象、原生堆、SQLite 和进程内存。
- 服务商测试会传出数据并可能计费。实际用量、缓存读取和服务商错误与离线结果分开记录。不要保存密钥或未限制范围的请求正文。

[实测结果](results.zh-CN.md) · [测试数据](../../tests/evaluation/tide/fixtures/)
