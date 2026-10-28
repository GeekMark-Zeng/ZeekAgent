---
status: expired
reviewed: 2026-10-13
---

# 对话中的即时记忆写入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [记忆存储与恢复](memories.md) · [当前能力](../../../overview/current-capabilities.md) · [任务清单](../implementation.md)

2026-09-14，I16i / R06-03：用户在对话中明确要求“记住”时，Build 主 Agent 可以调用 `remember_memory`，在本次模型工具循环中写入官方 Store。写入成功后，下次实际模型调用沿用既有相关记忆检索，满足相关性和预算时立即注入；不用等待任务结束或自动提取 Job。`automatic_extraction`、`retrieval_enabled` 均不控制这个显式写入工具。

## 参数与返回

| 参数 | 规则 |
|---|---|
| `content` | 必填，1–16384 字符，不能全为空白；一条完整事实 |
| `category` | 必填，`preference`、`structure`、`decision`、`constraint` |
| `source_quote` | 必填，1–4000 字符；原样引用本轮用户要求记住的文本，不能全为空白 |
| `scope` | 默认 `current`；有工作区写当前项目，无工作区写本地用户；`user` 显式写用户级；`workspace` 要求当前会话关联工作区 |
| `never_forget` | 默认 false；用户明确要求永久保存时设为 true，仍不表示每轮强制注入 |

模型不能传入任意 `workspace_id`、`session_id` 或 `user_id`，其他额外参数被拒绝。实际作用域由服务绑定的会话和工作区解析。

例如用户说“请永久记住，这个项目用 pytest”，工具参数为：

```json
{
  "content": "这个项目使用 pytest 运行测试。",
  "category": "decision",
  "source_quote": "请永久记住，这个项目用 pytest",
  "scope": "current",
  "never_forget": true
}
```

成功回执包含 `memory_id`、本次写入的 `saved_version`、读回时的 `current_status` 和 `current_memory`。`current_memory` 是从权威 Store 重新读取的完整 Memory，不能用关键词索引或写入缓存冒充。旧调用恢复时，如果该事实已经被用户删除或抑制，返回 `current_status=deleted_or_suppressed`、`current_memory=null`，保留原记忆 ID 和写入版本，不重新创建。

## 开放范围与权限

新接受的运行使用内部工具版本 33，内置 Build 默认声明该工具；可写自定义主 Agent 必须显式包含 `remember_memory`，或从内置 Build 继承。Plan、子 Agent、独立工作流及工作流 Agent 节点不开放。旧版本 1–32 的冻结 Run 恢复时不会新增工具。

工具必须同时满足冻结和实时的用户/项目工具列表、Agent 声明及权限上限。`workspace_readonly` 硬上限禁止记忆写入；用户或项目的 `permissions.automatic_level=workspace_readonly` 也会返回权限错误，本工具没有单独的临时审批放宽入口。要启用即时写入，需要明确配置允许写入的权限，并在必要时创建新 Run。默认 `workspace_full` 可以在上述受限用户/项目 namespace 内写入记忆；这不授予访问用户数据目录或工作区外文件的权限。

写入前检查当前 Run 代次、取消/引导边界及实时权限；等待共享记忆锁后再次检查。已经提交的持久写入意图属于已接受操作，后续权限收紧不撤销它，恢复仍可完成同一意图；不会因此接纳新的写入。

## 来源与恢复

服务只从当前 Turn 的真实用户消息、已生效引导和回答查找 `source_quote`。工具输出、文件和检索记忆不属于该查询来源。来源记录包含当前会话、Run、命中的用户消息 ID；`source_digest` 绑定稳定工具调用身份、消息版本和引用文本。这里校验的是来源可追溯性，“用户是否要求长期记住”仍由主 Agent 按工具说明理解，不把字符串匹配宣传成完整意图识别或安全证明。

运行与逻辑工具调用共同形成稳定幂等键，使用独立内部命名空间，不与 `POST /memories` 的客户端幂等键混用。底层复用 `MemoryService` / `MemoryJournal`：提交业务意图 → 官方 `BaseStore.aput` → 发布目录、索引、`memory.changed` 及幂等结果。业务 SQLite 写事务不会跨越 Store I/O。

Store 故障进入 `recovery_required`，中止本轮模型继续派发，不给模型一个“重试新写入”的普通失败结果。恢复 Store 可用性后，初始化或后续写入核对日志，再通过既有 Run resume 继续同一执行线。即使 Store 已成功而业务回执尚未发布，也只恢复原资源。显式删除后的旧调用重放不解除抑制；只有新的明确记住操作可以按既有手工写入规则解除同事实抑制。

## 客户端 API 与兼容性

以下路径均带 `/api/v1` 前缀，HTTP 请求和响应结构本批不变：

| API | 用途 |
|---|---|
| `POST /sessions/{id}/turns` | 发送要求记住的用户消息，由主 Agent 调用工具 |
| `GET /agents`、`GET /agents/{id}` | 读取定义中的 `remember_memory`；`effective_tools` 不是本次执行许可 |
| `GET /memories`、`GET /memories/{id}`、`POST /memory-search` | 读取或检索实际写入事实 |
| `POST /memories`、`PATCH /memories/{id}`、`DELETE /memories/{id}` | 既有手工记忆管理 |
| `GET /runs/{id}/snapshot`、`GET /events` | 恢复运行状态、观察工具执行和 `memory.changed` |
| `POST /runs/{id}/resume` | 使用最后确认的 checkpoint、版本和代次恢复同一运行 |
| `GET /sessions/{id}/context` | 查看最近实际模型调用使用的记忆来源 |

没有新增通用工具执行 HTTP 入口，也没有数据库迁移；设计规范保持 rc.52、151 操作 / 113 路径 / 302 Schema。固定工具从 24 增加为 25，内置 Build 定义及新运行的模型工具描述随之更新，输入 token 开销会增加；小窗口仍正常受既有上下文保护约束。完整兼容性说明见[变更记录](../../../reference/api/breaking-changes.md)。

## 验证与框架依据

[原生执行测试](../../../../../CoreService/tests/runtime/test_memory_tools.py)覆盖用户/项目作用域、Store 与下次模型输入、来源拒绝、只读/旧运行/工具列表、实时撤销及锁等待期间撤销、自定义主 Agent、Store 写入前后故障、恢复幂等和删除不复活。已有记忆 CRUD、相关注入、协议转换、Agent API 和执行回归单独运行；模拟 Provider 响应不替代真实模型遵循工具说明的效果验收。

已通过 `docs-langchain` 核对[从工具写长期记忆](https://docs.langchain.com/oss/python/langchain/long-term-memory#write-long-term-memory-from-tools)，通过 `reference-langchain` 核对 [BaseStore.aput](https://reference.langchain.com/python/langgraph.store/base/BaseStore/aput)。复用 LangChain 原生 StructuredTool/create_agent 和现有 Store 写入层，不引入 Deep Agents 或第二套 Agent 循环。
