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

## 2026-09-06 · I02 可启动服务与本机协议边界

- I01 提交：`d3b5cc4`。
- 增加 `zeekagent` / `python -m zeekagent` 启动入口，默认回环端口 8765；环境变量与命令行配置、用户数据目录、lifespan 管理的 SQLAlchemy/Saver/Store 独立连接和 WAL 初始化已接通。
- 实现 `getHealth`、`getCapabilities`，响应按设计 schema 校验；另提供运维 `/readyz` 和仅包含当前实现的 `/openapi.json`。没有为未实现业务注册占位成功接口；未开启 Swagger/ReDoc UI。
- 检查实际连接来源、Host、精确浏览器 Origin，禁用代理头信任；提供受限 CORS、请求 ID、统一错误、JSON 大小上限及重复键/非有限数值拒绝。校验失败和内部错误不回显请求敏感值。
- 验证：新增 26 项 API/配置场景。首次运行中的断言问题修正后仅重跑对应集合；内部 500 错误缺少 CORS 的问题先用测试复现，再修复并定向复测。相关场景现均通过；ruff/mypy、锁定环境同步及两个 CLI 入口验证通过。
- 本轮只运行受影响 API 测试及修复集合，未重复兼容测试或全量套件。已知依赖警告为 Starlette 对 AnyIO 旧别名的弃用提示，未影响当前结果。
- 限制：尚无业务迁移、资源写入、运行队列或模型执行；能力数组据实保持为空。HTTP 请求体当前只开放 JSON，文件上传随产物接口接入。单数据目录实例锁和业务事务随 I03 实现。
- 提交标题：`feat(core): add local FastAPI service and transport boundaries`。
