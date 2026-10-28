---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 工作区资料迁移

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[任务清单](../implementation.md) · [API 参考](../../../../reference/api/operations.md#exportworkspace)

## 可移植包

工作区导出返回服务拥有的 Job，完成后下载 `workspace.zip`。格式标识为 `zeek.workspace/1`，根文件为 `workspace.json`；图片和产物以内容摘要命名，Skill 目录以来源 ID 的摘要命名。原路径和来源标识只作为元数据，不直接用作导入目标路径。

机器结构见 [workspace-bundle.schema.json](../../../../reference/api/workspace-bundle.schema.json)。除 JSON Schema 外还校验字节摘要、类别选择、资源归属、父级图、完整工具消息关联和附件引用；仅通过 JSON Schema 不代表可以导入。

selection 的六类内容分别处理：

| 选择 | 包含内容 |
|---|---|
| configuration | 项目 `.zeek/config.yaml` 的声明；Provider ID 和凭据引用移除，Provider 默认禁用 |
| sessions | 当前保存的消息版本、轮次/输入、Run、上下文代次/pin 及公开子运行、尝试、Operation 记录；引用图片和产物完整收集 |
| memories | 当前项目的官方 Store 记忆，保留来源、状态和 never_forget；不把搜索索引当正文 |
| agents | 当前项目的 Agent 声明、来源身份与启用状态 |
| skills | 当前项目 Skill 声明及完整资源目录，保存摘要和执行位 |
| workflows | 当前项目的 V1 工作流声明；导出不编译或运行它 |

未选择的类别不采集；不迁移系统钥匙环、OAuth token、Grant、待审批决定、原生 checkpoint 或未经选择的工作副本文件。会话正文和显式产物属于用户选择的数据，其内容保持原样。

## 冻结与完整性

接受请求时读取同一业务事务中的会话版本和资源目录，检查 Store 记忆版本以及 Skill 定义摘要。每份源内容写入 BlobStore 并登记 Job 保留依赖；队列执行和重启只读取已冻结内容，不再次采集会话或文件。

选择中的附件缺失、摘要不匹配或不可读会使导出失败，不静默漏掉。字节和条目受到既有导出/安装配置限制。ZIP 使用固定条目时间和稳定顺序；结构校验拒绝重复身份、跨工作区会话/记忆、包外路径、未声明文件和错误摘要。工作流使用原有完整本地校验，Skill 声明必须与 SKILL.md 内容一致。

## 导入与恢复

导入接受上传 Artifact、本地目录/ZIP 或明确 Git 来源；接受时校验整个包、冻结源 ZIP、确定目标名称和配置摘要。原目录后续修改不会改变这个 Job。未包含的类别不能补选；目标必须是已注册工作区。

Agent、Skill 和工作流采用声明级重名检查。reject 保留现有资源并拒绝冲突，rename 为冲突声明生成新名称并调整包内可识别的引用；来源仍保存在原包。普通会话标题不是唯一键，允许重名，以新 ID 区分。配置键无法按名称复制为另一份生效配置：同键不同值须先解决冲突，不能借 rename 覆盖原值。配置写入前再次检查接受时的摘要。

导入后的 Agent/Skill/工作流默认未启用。内置继承在迁移时展开为完整声明；模型绑定、Provider 激活和凭据须在目标环境重新配置。工作流仍须编译，子图摘要及未选择的 MCP/外部依赖须在目标环境重新绑定。目标权限配置保留，不从来源提升权限。

会话、轮次、Run、Invocation、Attempt、消息和附件使用新的本地 ID。保留主/子运行关联、尝试父级、冻结消息版本、上下文代次和 pin；原先未结束的运行/尝试封存为取消，流式消息封存为失败。Build/Plan 与本机/隔离执行模式保留，自定义主 Agent 和模型需重新选择。新会话分配当前目标工作区的工作副本，不声称恢复迁移前的历史文件系统。

迁移不创建可恢复的原生 checkpoint，不重新派发源 Operation。原始公开 Operation、旧来源 ID 和完整输入保留在源 ZIP；导入后的消息/记忆引用该保留产物，可审计其原始版本。

声明与 Store 写入分步持久化，重启复用同一步骤；历史、附件登记、工作副本准备 Job 与导入 Job 完成共同提交。历史发布失败会回滚整套新会话。已完成的声明/记忆步骤可先可见，失败时不会自动删除用户可能已经修改的目标；修复后显式恢复同一 Job，成功步骤不重复创建。此流程是可恢复的分步导入，不承诺整个文件系统与 Store 跨资源原子回滚。
