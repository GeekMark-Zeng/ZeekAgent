# 文件工具的文本与二进制传输

[返回索引](../README.md) · [文件工具](file-tools.md) · [写入、快照与核对](file-mutations.md) · [任务清单](task-list.md)

## I10d：已交付范围

I10d 从 `file_tool_version=4` 开始提供编码读写；I10e 的新运行使用版本 5 并增加 Git 读取。Build 的 `write_file` 增加显式编码；Build/Plan 的 `read_file` 增加按字节分页。版本 1–3 保留各自原有工具和输入结构，升级不会让旧运行自动接受编码参数。Plan 的 `write_file` 继续使用原来的文本结构和 `.plan/` 路径例外；`edit_file` 仍只做 UTF-8 精确字符串替换。

继续使用 LangChain 原生 `StructuredTool.args_schema`、Pydantic 校验和 ToolNode 派发。通过 docs-langchain/reference-langchain 核对了[工具输入模型](https://docs.langchain.com/oss/python/langchain/tools#advanced-schema-definition)及 [StructuredTool 参数结构](https://reference.langchain.com/python/langchain-core/tools/structured/StructuredTool/args_schema)。没有引入新的框架或自行实现 Agent 循环。

## 读取

`read_file.encoding` 默认 `utf-8`，保留原来的文本结果结构和 BOM/换行处理。`start_line`、`max_lines` 省略或 null 时分别使用 1、200；仍最多 2000 行和 64 KiB 文本。

选择 `encoding=base64` 时读取原始字节：

```json
{"path":"image.bin","encoding":"base64","offset":0,"max_bytes":32768}
```

| 参数/结果 | 语义 |
|---|---|
| `offset` | 从 0 开始的字节偏移，省略或 null 使用 0 |
| `max_bytes` | 本页原始字节上限，省略或 null 使用 32768；允许 1–32768 |
| `expected_digest` | 可选的整个文件摘要；后续分页传入上页摘要，文件改变时返回冲突，避免拼接不同版本 |
| `content` | 本页字节的标准 Base64，保留 NUL、任意非 UTF-8 字节、BOM 和换行 |
| `digest` / `byte_length` | 整个原始文件的摘要和长度，不是当前页的摘要和长度 |
| `next_offset` | 下一页字节偏移；到达文件尾为 null |

字节模式不能传非 null 的 `start_line`/`max_lines`；文本模式不能传非 null 的 `offset`/`max_bytes`/`expected_digest`。明确拒绝混合分页，不静默忽略参数。偏移恰好等于文件长度时返回空页；超过文件长度则报错。空文件正常返回空内容和 null 下一页。

每一页都通过原有安全读取器检查整个文件及其身份，文件总大小仍不得超过工作副本 `max_file_bytes` 与 4 MiB 的较小值；不能用小分页绕过整个文件的读取上限。默认一页编码后约 44 KiB，受既有输出限制约束。Base64 读取是字节传输，不表示执行了图片理解或文档格式解析。

## 写入、覆盖与删除

`write_file.encoding` 默认 `utf-8`，`content` 为文本；选择 `base64` 时，`content` 必须为带正确填充的标准 Base64，不接受 URL-safe 字母表、空白、data URL、错误填充或非零填充位。空字符串表示空文件。

```json
{"path":"image.bin","encoding":"base64","content":"AP8B","expected_digest":null}
```

此例创建三个原始字节 `00 FF 01`。`expected_digest` 省略或 null 要求目标不存在；覆盖必须使用当前整个文件摘要。可先通过字节读取获得摘要，再覆盖或使用既有 `delete_file` 删除。错误编码、过期摘要及超限内容在文件副作用开始前拒绝。

新内容的**解码后字节数**不得超过工作副本文件上限与 4 MiB 的较小值；同时限制 Base64 输入字符数，避免先分配任意大的解码结果。现有目标也遵守相同文件上限。编码参数不允许绕过权限、文件类型、链接/junction、Git 管理目录或副本路径检查。

二进制写入复用 I10b 的父目录创建、摘要预检、Operation、受控写前/写后快照、产物下载及未知结果核对。生成内容以原始字节进入 Artifact 和 ChangeSet，不把 Base64 字符串当作文件内容，也不为二进制制造文本 diff。D47 的 workspace_full 文件免高危确认规则保持适用；原目录仍须经过显式审核应用，不能因编码参数直接写入。

## 交付限制

本次没有新增 REST 路由或改变 OpenAPI 资源结构。客户端仍通过现有消息、工具事件、Artifact 和 ChangeSet 接口读取记录。未提供分块写入/追加、超大文件编辑、递归目录删除或完整 Run checkpoint 恢复；I10 整项继续保留未完成。验证使用本机临时项目、原生 Agent 和模拟模型协议，不表示其他宿主平台、容器或真实 Provider 已验收。
