---
status: current
reviewed: 2026-12-27
---

# CoreService 兼容性核对记录

[English](rust-port.md) · [使用手册](../README.zh-CN.md)

用下面的矩阵判断每项测试能证明什么。契约匹配说明客户端仍能找到原操作，实际效果和失败处理还需要端到端验证。

## 公共接口

[兼容性检查程序](../../tooling/development/service-inventory.mjs)将客户端与服务端和[已封存的发布清单](../../evals/scenarios/core-service-v1.json)逐项比对。清单包括 196 条路径、243 个操作、546 份模式定义和 42 种事件。校验覆盖路由标识、参数和规范化后的定义。允许的差异限定于历史 SDK 元数据、运行策略版本、工作流单步说明和可选的桌面重置入口。在仓库根目录运行 `npm run check:contracts`。

## 功能与边界

| 范围 | 核对依据 | 结论边界 |
| --- | --- | --- |
| 历史资料 | [读取与导出](../../adapters/storage/history-rs/)使用按版本保存的样本，核对历史视图、文档和归属引用。 | 导入成功不会自动授权重做历史操作。 |
| 权限 | [目录规则回放](../../tests/compatibility/providers/instructions.test.mjs)覆盖原字节复制的源与目标、目录层级、大小及文件身份。 | 外部用户目录需要显式信任。 |
| 服务商 | [协议回放](../../tests/compatibility/providers/)在本地验证请求、流式响应、模型、工具、配置和拒绝分支。 | 本地回放不能证明所有账号、区域及第三方服务均可用。参阅[接入条件](../guides/providers-and-models.zh-CN.md)。 |
| 任务执行 | [原生运行时](../../core/runtime/)保留用户输入、工具日志和恢复游标。[实测对比](results.zh-CN.md)分别列出命令行检查与正式结论。 | 极简模式没有强制复核，单凭最终回答无法确定交付质量。 |
| 协调 | [本地联调](../../tests/compatibility/coordination/)核对派工、归属、用户回复、交接与汇报。 | 发出规划请求只说明开始规划。还需核对工单和实际执行。 |
| 检查点 | [运行时测试](../../tests/compatibility/runtime/)覆盖中断、暂停、失败和历史运行。 | 打开预览不写入。重放可能产生新用量，必须另行确认。 |
| 桌面端 | [客户端检查](../../tests/client/)覆盖启动、服务归属、模型选择、迁移预览和 Windows 打包。 | 开发环境启动通过，不能代替另一安装包的验证。 |

## 安全恢复

`选择检查点 → 查看影响 → 复查当前授权与文件 → 续接或独立重放`

- 暂停的任务只有在恢复游标有效时才能续接。服务重启后任务和已完成的操作保留原标识。外部结果未知时先核对。
- 已完成的历史任务可单独创建新运行，原记录仍可读取。过期预览、工作区变化、已关闭目标和耗尽的复核次数都不能静默开启新的执行权限。
- 恢复测试使用隔离数据库和项目。只检查列表时不要确认付费历史重放。离线资料处理见[恢复指南](../guides/recovery.zh-CN.md)。

[当前服务架构](../architecture/core-service-rust.zh-CN.md) · [负载实测](stability.zh-CN.md) · [发布清单](../roadmap/core-service-rust-migration.zh-CN.md)
