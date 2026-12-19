---
status: current
reviewed: 2026-12-19
---

# 安全地注册工具

[English](tool-contracts.md) · [使用手册](../../README.zh-CN.md)

1. 定义类型化参数和完整有效的示例。从[模块流水线示例](../../../CoreService/src/builtin/module_pipeline_example.py)开始，核对计划中的模块名、依赖、文件归属和检查项。
2. 通过[工具工厂](../../../CoreService/src/modules/execution/internal/runtime/tool_contracts.py)注册。[tool_examples.py](../../../CoreService/src/builtin/tool_examples.py) 中的固定示例必须通过实际参数模型校验。
3. 对按需发现的工具和别名保留相同的权限检查。文件版本在当前请求内解析。遵守上级委托的路径和权限。
4. 实际执行结果与模型建议分别记录。结果未知时，先核对原操作再决定是否重复执行。

用[示例回归测试](../../../CoreService/tests/runtime/test_module_pipeline_feedback.py)核对完整请求结构。执行边界见[隔离机制](../../architecture/tools.zh-CN.md)。
