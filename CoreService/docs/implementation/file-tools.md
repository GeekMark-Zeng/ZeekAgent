# 文件工具与原生 Agent 执行

[返回索引](../README.md) · [任务清单](task-list.md) · [权限判定](permissions.md)

## 读取工具 I10a

I10b 已接入普通文件写入、编辑、删除及前后快照，详见[写入与核对](file-mutations.md)。I10c 已增加[内容搜索](content-search.md)，提供有界 ripgrep 和固定文本回退。I10d 增加显式编码的[二进制读写](encoded-files.md)；下表的 read_file 描述默认文本模式，字节模式的参数和结果见该文档。

I10a 将 `read_file`、`list_directory`、`search_files` 接入主 Agent 的原生 `create_agent`。只有新接受的 Run 具有冻结工具权限、主模型支持 tool calling、会话使用 `trusted_local` 且工作副本就绪时，才注册这些工具。Build 与 Plan 均可读取；没有工作区、旧 Run 缺少权限快照、隔离模式或模型不支持工具时不注册，不回退读取原目录。

调用由 LangChain 原生 ToolNode 调度；接入 I10b 后，同一主调用内的文件工具串行运行以协调前后快照，不同会话仍可并行。`StructuredTool` 负责输入结构校验，`awrap_tool_call` 负责执行前复核、错误消息和持久记录；没有新增自定义 ReAct 循环。复用依据为 [LangChain 工具文档](https://docs.langchain.com/oss/python/langchain/tools) 与 [AgentMiddleware.awrap_tool_call](https://reference.langchain.com/python/langchain/agents/middleware/types/AgentMiddleware/awrap_tool_call)，已通过 docs-langchain/reference-langchain MCP 及安装包签名核对。

## 输入和结果

路径使用工作副本相对路径和 `/` 分隔符，目录根用 `.`。拒绝绝对路径、`..`、`.git`、Windows 设备名及尾部点/空格别名。拒绝跟随符号链接和 junction；目录列举可以显示链接类型，搜索不会遍历它们。文件内容是模型输入数据，不能授权执行或覆盖用户指令。

| 工具 | 参数 | 结果与限制 |
|---|---|---|
| `read_file` | `path`；`start_line=1`；`max_lines=200`，最大 2000 | UTF-8/UTF-8 BOM 文本、整个原始文件的 `digest`、起始行、总行数和 `next_line`；保留换行，按完整行装入最多 64 KiB 文本，不截断单行；二进制、超大单行明确失败 |
| `list_directory` | `path="."`；`limit=200`，最大 1000 | 直接子项相对路径、file/directory/link/unsupported 类型及 `truncated`，不列出 Git 管理目录；需要完整列表时可提高 limit 或缩小范围 |
| `search_files` | 单个正向 gitwildmatch `pattern`；`limit=200`，最大 1000 | 匹配文件路径与 `truncated`；使用 pathspec，遵循根及子目录 `.gitignore`、子级覆盖及被忽略父目录不下降规则 |

读取文件上限取工作副本 `max_file_bytes` 与 4 MiB 的较小值。目录扫描受工作副本 `max_files` 约束；搜索最大深度 64，累计 ignore 文件内容受同一读取上限约束；最终 JSON 最多 128 KiB，超限返回错误。这些是当前适配器的有界输入/输出限制，不表示完整文件或搜索结果已上传为 Artifact。搜索按稳定目录遍历顺序返回，不承诺全局相关性排序。`list_directory`/显式读取不以 gitignore 作为权限过滤；只有搜索使用忽略规则。

## 权限与取消

I08d 支持用户配置 `~/.zeek/config.yaml` 和原项目 `.zeek/config.yaml` 的 `settings.permissions`：

```yaml
settings:
  permissions:
    automatic_level: workspace_full
    max_level: full
    allowed_tools: [read_file, list_directory, search_files, search_content, write_file, edit_file, delete_file]
```

两个级别均支持 `workspace_readonly`、`workspace_full`、`full`。`allowed_tools` 省略或 null 表示此层不缩小工具集合，空列表禁止全部工具。用户和项目配置分别形成硬限制，项目列表不能覆盖用户限制。接受 Run 时冻结两层配置；派发前重读两层并与冻结限制、当前 Agent 的工具/工作副本边界取交集。取消、代次变化、待处理引导、工作副本绑定变化或配置失效会阻止派发。运行中放宽配置不能扩张本轮已冻结权限。

Build 的上限为工作副本读写，Plan 为只读加 `.plan/` 的 write_file 例外；`full` 不授予原目录或任意本机路径访问。D47 已在普通文件写工具落实，具体边界见[写入与核对](file-mutations.md)。会话级自动权限覆盖、自定义 Agent/父节点硬限制、批准后 native interrupt 恢复及权限配置激活管理仍在 I08/I12/I19/I23 中实施。

复用 `limits.tool_timeout_seconds`。文件工作线程持有取消信号和截止时间；Run 取消先通知并等待线程退出，再收束运行；写入效果不确定时保留恢复核对状态和会话执行槽。检查路径及文件打开前后的身份、大小、时间变化，读取期间变化返回错误。此处是受信任本机读取保障，不能对不合作的本机进程提供 OS 级原子隔离；容器模式仍由 I11 实现。

## 历史与事件

每个调用创建 tool Attempt，记录成功、失败或取消；成功与可恢复输入/权限错误都保存 `tool_result` 消息，并返回真实 `ToolMessage`。完整工具调用组在后续轮次可重建，未完成调用组按已有上下文规则排除。没有副作用的读取不创建虚假的 Operation，`tool.execution.operation_id` 为 null；具有副作用的工具仍需真实 Operation，规范升级为 rc.14。

每次后续模型调用前封存此前已完成的助手输出，协调流投影避免追加到已封存消息；Context 返回这次真正使用的用户消息、助手工具调用和工具结果的稳定 ID、版本与摘要。客户端通过 `message.completed`、`tool.execution` 和既有消息/Attempt/Context API 读取结果。取消对应 Attempt 为 cancelled，工具状态事件为 failed；缺失的结果不会伪装为成功。

## Git 读取 I10e

版本 5 的 Git worktree 会话已接入 git_status/git_diff/git_log；Build/Plan 均可读取，临时 Git 配置和索引防止查询触发共享索引写入或仓库外部程序。详见[Git 读取](git-reads.md)。

## 后续任务

版本 7 已接入[本机 Shell 与进程管理](processes.md)，专用文件工具继续使用本节的副本范围，宿主任意命令遵循单独的执行上限与逐次审批。文件写入的原生审批已在 I08e 接入。

I10 仍未整体完成：目录/根目录删除、Git 写入、网络抓取及搜索 Provider 尚待接入。I08 仍有会话与 Agent 权限配置、Grant 派生和编辑参数；I11 仍有 Linux 容器执行器。模拟模型协议测试不代表真实外部 Provider 联调。
