---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 会话导出、Gist 分享与 Job 恢复

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [附件存储](artifacts.md) · [操作核对](operations.md)

## 已交付入口

| 操作 | 返回 |
|---|---|
| POST /sessions/{id}/exports | 202 导出 Job |
| POST /sessions/{id}/share-previews | 201 本地 SharePreview，包含完整文件内容 |
| POST /sessions/{id}/shares | 202 发布 Job |
| GET /jobs/{id}/operations | Job 所属操作的固定快照分页 |
| POST /jobs/{id}/resume | 202 显式恢复同一 Job |

以上路径均以 `/api/v1` 开头。POST 需要 Idempotency-Key；resume 还需 Job 的 If-Match 与正文 expected_version 一致。完整数据结构见当前 OpenAPI；rc.42 的设计与运行接口均为 149 操作、111 路径，设计含 299 个模型。

## D54/D55：导出与冻结

接受请求时，在同一业务事务中捕获当前持久化消息版本、会话公开属性、调用记录、附件引用并建立 Job。后续聊天、排队或进程重启不重新读取历史。活动消息按捕获时版本与 status 导出，不能把尚未完成的文本冒充最终答案。默认省略子 Agent 消息详情，保留可用的子调用摘要；include_subagent_details 开启后，JSON 还包含公开 Invocation/Attempt/Operation 记录。没有读取模型私有推理、配置密钥、环境变量值或原始 checkpoint。

无附件选项时返回单个 HTML/Markdown/JSON 文件；启用 include_images 或 include_artifacts 时返回 ZIP，即便选中集合为空也包含主文档和 manifest.json。图片与其他产物独立选择，附件采用内容摘要作为稳定文件名，以相对链接引用；清单保存原 Artifact ID、摘要、展示名、包内路径及排除项。已选择的附件必须 ready 且字节通过 SHA-256/长度校验，失败不静默排除。ZIP 条目时间固定，同一输入重放得到相同字节。

HTML 对消息文本做转义并禁止脚本/远端资源；Markdown 使用长度大于正文反引号序列的代码围栏保留原始文本。附件链接由服务生成，不将模型文本解释成宿主文件路径。

导出成功返回 ExportJobResult.artifact_id，同时登记 Job.artifact_ids，使用原有附件下载接口。生成文件先原子落 blob，再登记稳定 Artifact ID、创建事件和保留引用；Job 完成前中断可以重放，不重复创建已登记产物。附件字节可能先于最终 Job 状态提交，不能将这种顺序称为跨文件系统事务原子性。

## D56/D57：先预览，再发布

预览默认 public，支持显式 secret；description、文件名/内容和可见性共同参与摘要。默认有效 30 分钟。创建预览只进行本地读取和渲染，客户端保留响应或使用原幂等请求读回；不会调用 GitHub。

Gist 仅附带选中的 UTF-8 文本产物。图片、二进制和未选附件出现在 excluded_artifact_ids；不把二进制转换成 base64。选中文本或主文档超限时返回错误，不截断内容。发布接受时检查会话归属、摘要、可见性与到期时间；接受后沿用冻结内容，后续聊天和排队期间到期不改变这次任务。一个预览只对应一个发布请求；重复点击返回原 Job，改变凭据或参数需新建预览。

服务仅向 `https://api.github.com/gists` 发送一次 POST，禁用环境代理、重定向和自动重试，响应读取有界。执行前重新读取所选 github_token，校验凭据用途/工作区与撤销状态。Token 只进入请求头，不保存进 Job、Operation、事件或导出。

接口与权限要求依据 [GitHub Gists 官方 API](https://docs.github.com/en/rest/gists/gists#create-a-gist) 核验；使用明确版本 `2026-03-10`。本地测试通过 HTTPX MockTransport 检查真实序列化与处理流程，没有实际创建公开 Gist。

## D58：未知结果核对与恢复

发布前创建 Job-owned Operation 并登记执行尝试。确认的 201 响应保存 Gist ID、HTTPS URL 和实际可见性；已记录成功的操作恢复时直接返回保存的结果。明确的客户端拒绝记为 failed；超时、服务端错误、重定向、异常/超限响应记为 unknown，Job 进入 recovery_required，诊断包含 operation_id。

客户端先通过 Job 操作列表找到待核对动作，再调用既有 Operation resolutions 提供证据。该调用仅核对，不自动派发。之后使用当前 Job 版本调用 resume；unknown/running/failed 操作仍阻止恢复，已明确 abort 的效果不能借恢复重发。确认成功时 result 应符合 ShareJobResult，确认未执行时恢复才会再次派发。普通失败且没有副作用的 Job 也可显式恢复原载荷，例如修复环境凭据后重试。

恢复保留原 Job ID、预览和目标；需要网络时再次读取当前凭据。Agent/checkpoint 续跑通过 Run 恢复接口处理，与 Job 恢复分别保留身份。

I26g1 将 Gist 成功回执校验前移到 Operation resolutions 事务内：缺失/不合法的 ShareJobResult 或与预览不同的可见性返回 422，操作保持 unknown，修正后仍可核对并续跑。不会先接受不可用结果，再在 Job 消费时失败。既有成功结果也复用同一校验器，详见[操作核对](operations.md)。

## 配置与边界

用户配置文件 `config.yaml` 的 `settings.exports` 可配置：

```yaml
settings:
  exports:
    max_bytes: 67108864
    gist_file_bytes: 1048576
    gist_total_bytes: 5242880
    gist_max_files: 20
    preview_ttl_seconds: 1800
```

这些是本服务额度，均要求正整数，并在启动时读取；不是 GitHub 创建上限。导出源快照、未压缩集合和最终文件分别受总量限制；上传仍受原 max_request_bytes 限制。较旧大产物在降低当前额度后可能无法读取，应恢复足够额度。

I15b/I15c 和 I25a 交付以上范围。工具/工作流生成产物的登记来源、完整保留清理与跨平台验收继续由其余清单承接，未标记整项 I15/I25 完成。
