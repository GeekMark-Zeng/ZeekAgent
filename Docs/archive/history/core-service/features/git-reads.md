---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Git 只读工具与会话副本

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [文件工具](../workspace-tool-evolution.md) · [审核与合入](changesets.md) · [任务清单](../implementation.md)

## I10e：已交付范围

新接受的 Run 冻结 `file_tool_version=5`。具有就绪 Git worktree 的受信任本机会话，Build/Plan 均可使用 `git_status`、`git_diff`、`git_log`。继续要求模型支持工具调用、冻结权限与当前权限允许相应工具。版本 1–4 不增加 Git 工具；非 Git、unborn 或子目录等 snapshot 副本不宣称具有 Git 查询能力。隔离模式不回退到本机。

这些工具通过既有原生 StructuredTool/ToolNode 派发，复用串行文件工具锁、运行代次/引导边界、Attempt、消息、SSE 和实际上下文来源；读取没有副作用 Operation。复用依据由 docs-langchain/reference-langchain 核对，见 [LangChain 工具输入模型](https://docs.langchain.com/oss/python/langchain/tools#advanced-schema-definition)及 [StructuredTool](https://reference.langchain.com/python/langchain-core/tools/structured/StructuredTool)。

本次没有新增 REST 路由、依赖包或 OpenAPI 资源模型。`git_commit`、push/pull 和其他写操作继续保持未交付，不能由本次读工具间接执行。

## 输入与输出

三个工具共用可选 `path="."`，使用会话副本相对路径和字面含义，不展开 glob、Git pathspec magic 或命令选项。文件或目录可以已删除；越界、Git 管理路径、链接/junction 和 Windows 路径别名仍受现有校验限制。结果均带 `head`、`path` 和 `scope="session_copy"`。

| 工具 | 参数 | 结果 |
|---|---|---|
| `git_status` | `limit=200`，最大 1000 | `entries` 中的相对路径与两字符 `status`；`truncated` 表示数量或输出截断 |
| `git_diff` | `comparison=head/unstaged/staged`，默认 head；`context_lines=3`，允许 0–20 | 可读 `diff`、`comparison`、`truncated`、`includes_untracked=false` |
| `git_log` | `limit=20`，最大 100；`skip=0`，最大 10000；可空 `expected_head` | `commits`、`truncated`、`next_skip`、`continuation_unavailable` |

`git_status` 遵循 porcelain v1 的两列语义，第一列是索引相对 HEAD 的状态，第二列是工作目录相对索引的状态，`??` 表示未跟踪。关闭 rename 检测，重命名以增删体现；变更审核自己的精确 rename 识别保持不变。未跟踪文件遵循副本内 `.gitignore`，不读取用户全局排除或共享仓库 `info/exclude`。格式依据见 [Git status 文档](https://git-scm.com/docs/git-status)。

`git_diff` 的 head 比较当前副本内容与其 HEAD；unstaged 比较内容与索引；staged 比较索引与 HEAD。未跟踪内容不在 diff 中，可用 status 定位后读取文件。二进制使用 Git 的差异提示，不执行 textconv 或输出 Base64 补丁。默认最多保留约 48 KiB 原始输出的完整行，超出明确标记 truncated；非 UTF-8 展示字节使用替换字符，结果是可读预览，不承诺可直接应用的完整补丁。[Git diff 文档](https://git-scm.com/docs/git-diff)

`git_log` 从副本当前 detached HEAD 遍历本地历史，返回完整提交 ID、空格分隔的 parents、author、authored_at 和 subject。默认不附加路径过滤，因此保留空提交；指定文件/子目录时遵循 Git 的路径历史筛选。后续页可以带上首次返回的 head 作为 expected_head，HEAD 改变则返回冲突，避免混合不同执行线的历史。超过 offset 限额或单条摘要超出输出预算时，truncated 为 true、next_skip 为 null，continuation_unavailable 分别为 offset_limit 或 entry_too_large；应缩小范围，不返回无法使用的续页参数。[Git log 文档](https://git-scm.com/docs/git-log)

Git 的 HEAD 比较与服务的 ChangeSet 基线是不同语义：创建会话时纳入的未提交改动，以及之后的审核基线推进，不会自动形成 Git commit。原项目后来的编辑、提交和当前分支也不会代替副本的执行线。

## 临时 Git 读取环境

只读命令也可能受 Git 配置中的外部程序影响。每次查询创建临时 Git 管理目录，复制有界 HEAD、索引及存在时的 shallow 边界，通过原生 alternate object directory 只读共享仓库对象。SHA-1/SHA-256 根据已保存 HEAD 格式建立临时仓库配置，不复制原仓库配置、hooks、替换引用或签名验证设置。

仅从绝对 PATH 目录查找 Git；Windows 只接受 git.exe，不隐式搜索当前目录或执行命令脚本。清除继承的 GIT_* 路由变量，关闭全局/系统配置、可选索引更新、远程协议、交互认证、延迟抓取、外部 diff/textconv 和 fsmonitor。命令参数由服务固定生成，无 Shell 和调用方任意参数。环境机制依据见 [Git 环境与命令选项](https://git-scm.com/docs/git)及 [Git 仓库布局](https://git-scm.com/docs/gitrepository-layout)。

索引更新即使发生也仅影响临时副本；结果返回前再次核对工作副本身份、Git 指针/反向绑定、HEAD、索引和 commondir 内容。外部变更造成不一致则拒绝结果。普通工作文件仍是命令执行时的实时观察，不宣称对不合作编辑器提供整个目录的原子快照。

全程沿用工具超时/取消信号；stdout 上限 4 MiB，stderr 上限 64 KiB，超限失败并要求缩小范围。进程输出写临时文件，监测后终止并等待退出，最后回收临时资源。最终工具 JSON 仍受既有 128 KiB 限制。Git 缺失、元数据无效、本地对象不可用或不支持的索引格式均明确报错，不自动联网修复。

## 验收边界

已验证本机真实 Git 的状态、三种 diff、日志/空提交、字面路径、二进制提示、截断、SHA-256、配置隔离、索引变化和超时/输出清理，以及 Build/Plan 原生 Agent 工具往返。模型响应使用模拟协议；未连接真实 Provider，也未将 Windows 验证描述为其他平台或容器验收。

当前查询要求服务创建的 linked worktree 和 detached HEAD。外部手动切换为符号 HEAD、split/sparse 等特殊索引或不完整对象库可能明确失败；不修改它们以“修复”查询。原目录 Git 写入口、后台进程治理和完整恢复仍由 I10/I11/I25 继续承接。
