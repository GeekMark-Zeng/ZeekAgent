# 工作区资料迁移

[任务清单](task-list.md) · [API 参考](../api/api-reference.md#exportworkspace)

## 可移植包

工作区导出返回服务拥有的 Job，完成后下载 `workspace.zip`。格式标识为 `zeek.workspace/1`，根文件为 `workspace.json`；图片和产物以内容摘要命名，Skill 目录以来源 ID 的摘要命名。原路径和来源标识只作为元数据，不直接用作导入目标路径。

selection 的六类内容分别处理：

| 选择 | 包含内容 |
|---|---|
| configuration | 项目 `.zeek/config.yaml` 的声明；Provider ID 和凭据引用移除，Provider 默认禁用 |
| sessions | 当前保存的消息版本及公开子运行、尝试、Operation 记录；引用图片和产物完整收集 |
| memories | 当前项目的官方 Store 记忆，保留来源、状态和 never_forget；不把搜索索引当正文 |
| agents | 当前项目的 Agent 声明、来源身份与启用状态 |
| skills | 当前项目 Skill 声明及完整资源目录，保存摘要和执行位 |
| workflows | 当前项目的 V1 工作流声明；导出不编译或运行它 |

未选择的类别不采集；不迁移系统钥匙环、OAuth token、Grant、待审批决定、原生 checkpoint 或未经选择的工作副本文件。会话正文和显式产物属于用户选择的数据，其内容保持原样。

## 冻结与完整性

接受请求时读取同一业务事务中的会话版本和资源目录，检查 Store 记忆版本以及 Skill 定义摘要。每份源内容写入 BlobStore 并登记 Job 保留依赖；队列执行和重启只读取已冻结内容，不再次采集会话或文件。

选择中的附件缺失、摘要不匹配或不可读会使导出失败，不静默漏掉。字节和条目受到既有导出/安装配置限制。ZIP 使用固定条目时间和稳定顺序；结构校验拒绝重复身份、跨工作区会话/记忆、包外路径、未声明文件和错误摘要。工作流使用原有完整本地校验，Skill 声明必须与 SKILL.md 内容一致。

## 实施状态

已交付导出 HTTP/Job、冻结内容、文件包和迁移格式校验。导入 Job、目标冲突策略与身份重建继续在同一任务中实施；不能把可下载 ZIP 视为整个迁移流程已完成。
