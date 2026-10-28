---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# RunPod 队列端点接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3ae。`langchain-runpod 0.2.0` 原生类与 41 包 Windows x64/Python 3.12 完整哈希锁已接入。配置 `integration_id=chatrunpod`、`protocol=runpod_jobs`、已安装的 `sdk_runtime_ref`、明确端点根和凭据引用。官方根为 `https://api.runpod.ai/v2`，模型 Profile 的 name 表示已部署的 endpoint ID，只允许 1–200 个字母、数字、下划线和连字符。

每次模型尝试向 `/{endpoint_id}/run` 提交一次，按原生间隔查询返回任务的 `/{endpoint_id}/status/{job_id}`，直到完成、失败或超时。同一尝试不重新提交、不调用 retry/purge 等管理操作。核心服务核对返回 ID，SDK 不能改查其他任务。每个请求重新检查目标和凭据，保持现有的模型尝试、授权与重试规则。

复用原生提示词构造，同时在 `input.messages` 保留完整标准历史、图片和工具消息；输出额度仍在 `input.max_tokens`，思考强度、工具与结构化 Schema 按用户声明透传。标准文本 Worker 可以消费 prompt；图片、工具或 Schema 需要实际部署的 Worker 实现对应 messages/参数，不能只因为平台提供任意 JSON 输入就声称任意 Worker 支持多模态。没有针对模型名或目录静态标签的能力否决。

支持原生常见完整文本输出、text/output/generated_text 字段、单个 vLLM choices.tokens 结果，以及自定义聊天 Worker 的标准 assistant message/tool_calls。未知格式明确失败，不把任意 JSON 字符串化为成功回答。原生 SDK 的逐字符模拟流式和按字符累加 token 已替换；只投影完成的消息，只有实际完整且一致的用量才结算，缺失用量保持未知。成功响应元数据保存实际 runpod_job_id。

本地取消、超时或异常退出时，核心对已知且未结束的任务尝试 `/{endpoint_id}/cancel/{job_id}`，最长等待 5 秒；返回必须确认相同任务的 CANCELLED，未确认时记录服务日志诊断。提交结果未知、网络不可用、进程被强杀或凭据已撤销时，无法保证远端停止，应在 RunPod 控制台核对。请求设置 executionTimeout 限制远端执行时长，但它不表示本地取消已成功。自动恢复不会把未确认的取消当成已完成；本接入不新增 RunPod 后台任务管理 API。

队列端点没有模型列表，模型发现接口返回 422 model_capability_unsupported；用户显式配置 endpoint ID。OpenAI 兼容的 RunPod HTTP 端点仍可使用已有自定义 Chat 配置，本原生条目负责队列协议。

API rc.59 新增 runpod_jobs 协议枚举，151 操作/113 路径/306 Schema 不变。严格客户端读取目录或使用新配置前更新枚举；旧配置序列化不变。真实 GPU Worker、远端取消与其他平台按[用户验收](../../verification/core-service/user-acceptance.md)执行。

已验证原生进程、同任务轮询、标准/自定义输入、工具两轮、完整输出与未知用量、失败状态、取消、身份变化、核心请求范围限制，以及 HTTP Run/Context 与不支持模型发现的明确返回。来源：[RunPod 请求文档](https://docs.runpod.io/serverless/endpoints/send-requests)、[操作参考](https://docs.runpod.io/serverless/endpoints/operation-reference)、固定包源码及 docs-langchain 的聊天目录。验证使用本地模拟端点，不宣称真实 GPU 账号验收已完成。
