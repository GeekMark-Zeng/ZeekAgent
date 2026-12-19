---
status: current
reviewed: 2026-12-19
---

# Register a tool safely

[简体中文](tool-contracts.zh-CN.md) · [Handbook](../../README.md)

1. Define typed arguments and a complete, valid example. Start with the [module pipeline example](../../../CoreService/src/builtin/module_pipeline_example.py). Match the plan's module names, dependencies, file ownership and checks.
2. Register through the [tool factory](../../../CoreService/src/modules/execution/internal/runtime/tool_contracts.py). Fixed examples in [tool_examples.py](../../../CoreService/src/builtin/tool_examples.py) must pass their actual argument model.
3. Apply the same permission checks to discovered tools and aliases. Resolve file versions within the current request. Honor the parent assignment's paths and privileges.
4. Record observed results separately from model suggestions. When execution status is unknown, reconcile its original operation before repeating it.

Check the complete request shape in [the example regression](../../../CoreService/tests/runtime/test_module_pipeline_feedback.py). See [isolation](../../architecture/tools.md) for execution boundaries.
