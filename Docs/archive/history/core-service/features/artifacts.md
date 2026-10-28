---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 附件存储与图片输入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

当前提供上传、元数据、内容下载和运行引用分页四个接口。内容写入用户数据目录 `blobs/<sha256>`，数据库保存不可变元数据；客户端文件名只用于下载展示，绝不参与存储路径。文件先原子发布，再提交元数据、幂等响应和创建事件。中断可能留下尚未引用的完整 blob，保留清理由 I25 承接；不会提交仍在写入的 ready 资源。

上传使用 `multipart/form-data`，需要 `Idempotency-Key`。接收一个 `file`，可选 `purpose`、`session_id`、`filename`；重复或未知字段拒绝。整个请求（含 multipart 边界）受 `max_request_bytes` 限制，默认 16 MiB，在表单解析前执行。文件类型识别支持 PNG/JPEG/GIF/WebP 签名和不含二进制控制字符的 UTF-8 文本；签名识别不等于完整像素解码或恶意内容扫描。声明的图片 MIME 不匹配时拒绝。import/evidence 可保留不透明二进制，上传本身不解析或执行它。

下载校验长度与 SHA-256，损坏或丢失返回 503。Content-Disposition 始终为 attachment，文件名经过路径剥离、控制字符清理和编码；返回存储 MIME、长度、摘要 ETag、Accept-Ranges。单个 `bytes=start-end`、开放结束位置和后缀区间受支持，越界或多个区间返回 416 与 `Content-Range: bytes */length`。下载不接受文件路径。

运行产物分页目前列出当前轮次消息与 attachments 实际引用的已存储附件，首读形成不可变分页快照；后续工具生成产物会扩充登记来源。不存在的运行返回 404，不返回伪造空集合。

模型输入从历史中的 artifact_id 解析，下载与模型读取共用完整性检查；实际图片字节计入上下文投影大小限制。视觉能力和声明的 image_media_types 在请求前校验，备用模型同样校验。空 image_media_types 表示未细分格式限制，仍须 vision=true。import 产物不能作为图片发送。原始历史继续保存 ID，不将 base64 回写进业务消息。

通过 docs-langchain 与 reference-langchain 核对了[图片内容块](https://docs.langchain.com/oss/python/langchain/messages#content-block-reference)及 [ImageContentBlock](https://reference.langchain.com/python/langchain-core/messages/content/ImageContentBlock)。锁定版本的标准图片转换丢弃 extras.detail，因此采用三种已安装原生模型集成都接受的 image_url/data URI 表示；OpenAI Chat/Responses 保留 detail，Anthropic 使用原生转换为图片 source。三协议测试通过真实 LangChain/SDK 和 MockTransport 完成，无真实外部请求。

会话导出、Gist 和 Job 生成产物已交付，见[导出与分享](exports.md)。文本附件自动注入、文件解析、工具生成来源和完整 GC 依赖清理继续实施，本页不表示 I15 整项完成。
