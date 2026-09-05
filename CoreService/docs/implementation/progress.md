# CoreService 实施记录

[返回文档总索引](../README.md) · [任务清单](task-list.md)

本文件按重要改动记录实现范围、验证、限制和提交标题。提交短哈希在后续记录中补充；本条记录与对应改动同次提交，可用标题在仓库 Git 历史中定位。

## 2026-09-06 · I00 实施启动

- 用户明确要求开始编码、先列任务清单、重要改动完成后记录并提交；不再沿用设计阶段的待实现授权状态。
- 建立 I00–I27 清单，覆盖既有 V1 功能、API/模型契约及跨平台交付；V2 与客户端边界保持既定决定。
- 所有新文件限定在 `CoreService/`。当前仓库提交基线为 `8b526a7`，启动时工作区干净。
- 已核对目录、技术栈、已确认决策与需求分组；正在按模块读取完整规格和核验实际依赖。
- 验证：本次只新增实施文档与导航，不运行应用测试。
- 提交标题：`docs(core): record implementation plan and authorization`。

后续状态以任务勾选和实际验证结果为准，不能由“接口已设计”推断“服务已实现”。

## 2026-09-06 · I01 工程与框架依赖

- I00 提交：`c0897ff`。
- 建立 Python 3.12、uv/setuptools 包、精确依赖锁、类型标记和 ruff/mypy/pytest 配置；本地辅助工具与缓存留在被忽略的 CoreService 目录内。
- 核对两个 LangChain MCP 来源，并以实际包验证嵌套图 v3 流、Saver/Store 同库重开、interrupt 恢复、新 MCPAdapter 工具调用及受限 JSONLogic；没有引入 Deep Agents。
- 验证：`pytest tests/compatibility -q` 4 项通过，ruff/mypy/锁一致性/构建通过。只运行新增的兼容测试集合，没有额外运行全量套件。
- 限制：当前是工程基础，尚无业务 HTTP 接口；外部服务、其他操作系统和 OAuth 等验证未完成，详见 [依赖验证记录](dependency-validation.md)。
- 提交标题：`build(core): establish pinned Python and LangGraph foundation`。
