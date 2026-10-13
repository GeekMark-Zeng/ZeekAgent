---
status: current
reviewed: 2026-10-13
---

# 首条消息创建会话

> 当前接口按 rc.83 核对；会话实时权限和直接工作区行为见[工作区与工具](workspace-and-tools.md)。以下框架调研与缺陷调查另标历史日期，不表示保留旧格式兼容路径。

[返回索引](../../README.md) · [任务清单](../../history/core-service/implementation.md)

## 2026-09-18 框架调研记录

2026-09-18 使用 docs-langchain 和 reference-langchain MCP 核对。LangSmith 平台发布记录提到自动线程标题，但本项目使用的 Python OSS LangChain/LangGraph 未提供可直接代替业务会话创建的专用函数。平台 thread API 也不负责本服务的 Session、消息、权限和工作副本事务。

复用现有 `StructuredJobModel`，底层使用 LangChain `create_agent`、原生结构化输出和异步调用；不引入 Deep Agents 或远端 LangSmith 服务。引用：[平台发布记录](https://docs.langchain.com/langsmith/self-hosted-changelog)、[create_agent](https://reference.langchain.com/python/langchain/agents/factory/create_agent)、[异步模型调用](https://reference.langchain.com/python/langchain-core/language_models/chat_models/BaseChatModel/ainvoke)。

## 当前契约

POST /api/v1/sessions 接收首条 input，不允许空会话或自填 title。原子保存 Session、原始消息、Turn、Run、副本准备任务和 session_title Job，201 立即返回 session/run/title_usage/title_job_id。没有同步标题模型调用。

session.title 先显示首条文本的单行摘要（最多 80 字符），仅图片/附件使用临时说明。主任务正常执行，等首轮结束或进入人工等待/暂停/待恢复状态后，JobDispatcher 才领取标题 Job；排队不占 worker 或模型额度，也不会在并发额度为 1 时抢先阻塞本轮。标题继续复用 StructuredJobModel、原生 LangChain 结构化输出和模型适配，执行超时 60 秒；文本最多 4,000 字符，支持图片，普通附件仅提供文件名和类型，不启用业务工具/项目记忆/远程 tracing。

后台成功发布会增加 Session.version，并发送会话范围 configuration.changed；Job.status 含所属 run_id。客户端继续监听会话事件或轮询 `GET /api/v1/jobs/{title_job_id}`，最终读取 Session 和 Job.result.usage，不能随 run.finished 一同停止所有标题观察。新接受结果 title_usage 为 unknown/unavailable。当前代码不提供 rc.68 创建协议或幂等记录转换路径。

标题失败仅记录 Job diagnostics，保留临时标题，不影响首轮消息；通过 Job resume 显式重试。进程中断后标题任务可恢复，但远端已发生调用的计费不能保证恰好一次。PATCH title 会在同一事务内标记用户改名，后台发布时重新校验，永不覆盖用户标题；包括改名后恢复相同文本的情况。未开始的标题任务遇到用户改名会直接跳过模型调用。

## 2026-09-19 首轮无消息的历史调查

旧同步标题流程确实会阻塞首轮入队，慢标题/失败标题可导致 Agent 没有机会回复，已先复现再修复。新测试验证会话/首条消息/Run 原子保存、正常首轮回复、工作副本 ready 后执行以及 Run 范围 SSE 晚订阅补发。用户原服务已停止，没有那次运行记录，不能断言其具体原因；正常接受后的消息丢失未复现。

工作区会话仍需等待副本 ready；准备失败的诊断通过 WorkingCopy/Job 获取和恢复，不绕过隔离直接运行。纯会话范围 SSE 首次订阅不会历史回放，客户端应读取历史/快照，或按 run_id 订阅以回放首轮输出。

## 现行入口与历史证据

当前 Studio 已使用 [SessionFromMessage 创建入口](../../reference/api/operations.md#createsessionfrommessage)，新建页面在首条消息发送前不创建服务端会话。原始 rc.68 决策、同步标题验收和 rc.69 调整保留在[接口演进历史](../../reference/api/breaking-changes.md#rc68--rc69首轮优先与异步标题)及[实施记录](../../history/core-service/implementation.md)，不作为当前迁移或兼容承诺。

可通过只读 API `GET /api/v1/sessions/{session_id}/title-job` 找回标题任务，无需依赖创建响应或尚未过期的 SSE；会话没有此任务时返回 404。
