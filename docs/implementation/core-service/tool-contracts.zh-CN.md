---
status: current
reviewed: 2026-12-27
---

# 安全地注册工具

[English](tool-contracts.md) · [使用手册](../../README.zh-CN.md)

1. 在[工具目录](../../../core/tools/src/definitions.rs)定义参数。多阶段任务对照[模块契约](../../../core/tools/src/pipeline.rs)核对名称、依赖、文件归属和验收要求。
2. 在 [Surface](../../../core/tools/src/lib.rs) 统一管理按需发现、直接调用和极简模式别名。[服务](../../../apps/server/src/runtime/tools.rs)在派发前重新解析请求，参数校验本身不授权。
3. 对按需发现的工具和别名保留相同的权限检查。文件版本在当前请求内解析。遵守上级委托的路径和权限。
4. 实际执行结果与模型建议分别记录。结果未知时，先核对原操作再决定是否重复执行。

执行 `cargo test -p zeekagent-tools` 核对[工具契约](../../../core/tools/tests/)，用 `cargo test -p zeekagent-storage --test delegations` 检查[模块归属](../../../adapters/storage/native/tests/delegations/modules.rs)。开放执行前请核对[隔离边界](../../architecture/tools.zh-CN.md)。

运行 `cargo test --locked -p zeekagent-delegation --test pipeline` 验证[双模块示例](../../../resources/workflows/module-pipeline.json)。示例包含两项局部检查和一项联调检查，不会写入用户资料。
