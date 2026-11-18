---
status: current
reviewed: 2026-11-19
---

# 首条消息创建会话与后台标题

客户端在首条输入发送前保留本地草稿，不预先创建空服务端会话。`POST /api/v1/sessions` 接收首条 `input`，原子保存 Session、原始消息、Turn、Run 及标题 Job；工作区还按原流程准备执行视图。接受响应立即返回 `session`、`run`、`title_usage` 和 `title_job_id`，不等待标题模型。

## 标题调度

Session 最初使用首条文本的单行摘要，最多 80 字符；只有图片或附件时使用临时说明。标题由独立 `session_title` Job 尽早生成，主任务不因标题失败而停止。

首个运行任务仍在排队时，后台标题不能抢先领取。任务离开队列的事务提交后会唤醒作业调度器。冻结配置允许多个模型并发时，标题此时可以和主任务并行，不必等整轮结束；只有一个并发名额且首轮仍在运行时，仍须等主输出流真实成功结束，意图或摘要等私有模型调用不能解除首回复优先级。首轮进入非活动状态时也可处理标题。主任务和标题共用原有模型并发名额。

标题复用 `StructuredJobModel`、原生结构化输出和现有适配器，单次执行超时 60 秒，文本输入最多 4,000 字符；附件只提供必要身份，不开放业务工具或项目记忆。标题用量与主任务分开记录。

## 发布与恢复

成功发布增加 `Session.version` 并发送会话范围 `configuration.changed`。客户端继续观察标题 Job 或查询 `GET /api/v1/sessions/{session_id}/title-job`，不能在 Run 结束时停止所有标题观察；没有标题 Job 时查询返回 404。创建响应的标题用量尚不可用时明确显示未知。

用户手动改名在事务中受到保护，后台发布重新校验，不覆盖用户标题；尚未开始的标题任务发现手动改名便跳过调用。标题失败保留临时标题与诊断，可通过原 Job 恢复机制重试，不新建首轮运行。远端已发生调用的计费不能保证恰好一次。

创建或网络结果未知时保留原幂等身份，先核对服务状态；副本准备失败通过所属 Job 和视图诊断处理，不绕过隔离直接运行。会话 SSE 首次订阅不承诺回放全部历史，客户端先读快照；Run 订阅按其协议补发。

主要入口：[service/application/session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py)、[storage/application/jobs.py](../../../CoreService/src/modules/storage/internal/application/jobs.py)、标题处理器与 [storage/persistence/session_titles.py](../../../CoreService/src/modules/storage/internal/persistence/session_titles.py)。完整字段见[API 参考](../../reference/api/api-reference.md)，调度边界见[多 Agent 通信](multi-agent-boundaries.md)。
