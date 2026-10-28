---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 工作区外文件访问

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md) · [文件工具](../workspace-tool-evolution.md)

运行配置版本 28 接入外部读取：read_file、list_directory、search_files、search_content。仍通过原生 ToolNode、ToolMessage 和 interrupt 执行，不新增 Agent 循环或文件调用 HTTP 入口。版本 31 增加外部普通文件的 write_file、edit_file 和 delete_file。工作副本子目录删除已由版本 29 接入，见[文件修改](../workspace-tool-evolution.md)。

## 路径和权限

有工作副本时，读取支持副本相对路径或显式本机绝对路径；父目录路径归一化后若越界，按外部访问判定。无工作区时必须给绝对路径。外部结果提供 root_path，路径项相对于该根；副本内结果保持副本相对路径。

读取前先检查硬权限和实际路径，再按冻结/实时用户、项目、Agent 及父级限制取交集。外部读取要求所有有效上限允许 full；内置 Build 的 workspace_full 上限不会因这项能力自动扩大。没有工作区时不套用不存在的项目自动授权层。若当前有效自动级别仍不足以放行，则登记精确授权请求并等待用户决定，批准前不打开文件正文。

普通请求可按会话、项目或用户范围保存 Grant，匹配工具参数、实际路径、读取根身份及执行模式；不会把授权泛化到其他文件或新参数。执行前重新检查上限、授权和根目录身份；撤销、参数编辑及目录替换不会沿用不匹配的旧授权。支持原生审批参数编辑，实际读取与公开提示使用用户修改后的参数。

已知凭据目录/文件名、密钥文件和工作副本外的服务数据目录读取逐次确认，外部目录全文搜索也逐次确认，不提供可复用 Grant。workspace_full 对工作副本内文件的 D47 免额外高危确认规则保持有效。权限判定不能凭文件名识别任意正文里的所有秘密；已授权的历史读取记录不会因后来撤销 Grant 被抹除。

拒绝网络共享/设备路径、驱动器相对路径、符号链接、junction 和 Git 管理目录；只读取普通文件或列举普通目录。应提供真实本机路径。读取代理复用既有字节/编码、路径身份检查、输出上限、取消及超时控制；隔离会话通过服务的受控文件代理读取，不因此授予容器任意主机目录挂载。

## 搜索范围与记录

search_files 增加可选 path，默认 `.`；pattern 相对于所选目录。副本内子目录搜索继承上层 gitignore，结果保留副本相对路径；外部搜索以授权目录作为根，不自动读取根外规则。名称搜索和目录列举不打开目标文件正文。

授权请求使用 normalized_action.kind=file_read_permission 的 Operation，它记录授权意图，不代表文件写入或待核对副作用。实际只读工具执行仍记录 tool Attempt、tool_result 及 operation_id=null 的工具事件；返回结果可携带 authorization_operation_id 关联授权。该意图保持 not_started 不表示读取尚未发生，执行结果以工具记录为准。

已验证批准前无正文读取、拒绝、精确 Grant 复用/撤销、凭据逐次确认、参数编辑、目录替换、默认上限不可越过、工作副本 D47、无工作区自动级别、目录/搜索范围、链接拒绝和畸形路径。17 项新增及 36 项既有相关功能验证分批通过，1 项宿主权限相关测试跳过；真实其他操作系统仍需验收。

## 外部普通文件修改（版本 31）

无工作区会话也可由具有 full 上限的自定义主 Agent 使用三个文件修改工具。参数沿用现有文件工具：覆盖、编辑或删除必须提供当前 expected_digest；创建时省略或 null 表示文件必须不存在；write_file 支持 UTF-8/base64 并创建缺失父目录。工作副本仍使用相对路径；无工作区必须提供绝对本机路径。上限仍取配置与 4 MiB 的较小值。

默认 Build 的 workspace_full 上限没有扩大。冻结/实时用户、项目、Agent 和父级权限均生效；Plan 和委托的副本文件范围不能授权外部写入。已登记项目的原目录通过审核应用变更，服务数据通过资源 API 修改，外部工具不能绕过这些入口；目录删除仍只支持会话工作副本子目录。链接、junction、Git 管理数据、设备/共享路径和特殊文件均拒绝。

普通越界操作按精确参数、路径、根身份和执行模式审批，可保存会话/项目/用户 Grant。已知凭据、Agent 配置路径及系统目录逐次审批，不提供可复用授权；full 自动级别可执行普通外部文件操作，但不跳过这些逐次审批。审批前不打开原文件正文。每次恢复和实际效果前重读权限及目标身份；批准或记住授权不覆盖摘要冲突、撤销和根目录替换。参数编辑仅执行最终批准的目标。

每次修改登记 kind=external_file 的真实 Operation，execution_context.working_copy_id 为 null，不混入副本变更集合。原文件和实际结果分别发布为不可变二进制 Artifact，origin.kind=tool，file_stage 为 before/after，由该 Operation 保护；不存在的一侧对应 Artifact ID 为 null。结果提供 path、root_path、operation_id、digest、before_file_artifact_id、after_file_artifact_id 和 status，不伪造整个外部目录的快照。

同一服务内相同目标的外部修改串行，进入执行前再次核对摘要。已存在 running/unknown 效果时，其他会话对同一目标的修改也进入恢复核对；不自动覆盖未知结果。效果或收据不确定时停止后续模型调用。已确认成功的收据在原生恢复中复用，保留用户之后的文件修改，包括原操作创建了父目录的情况。外部文件修改不由会话分叉、checkpoint 或副本审核自动回滚。

专项验证覆盖审批/拒绝、创建父目录、覆盖/编辑/删除、二进制前后产物、内容/权限/根替换、管理目录保护、Grant 复用/撤销、参数编辑、自动权限/凭据逐次审批、未知结果跨会话保护、并发摘要冲突和成功收据恢复。与读取工具相同，这些本机检查不构成对不合作外部进程的 OS 级原子隔离；隔离会话经服务代理操作已授权文件，不扩大容器挂载。

## 外部文件成功核对（I26g4c）

已补齐严格成功回执、人工证据来源、缺失证据声明及原生续跑；Run 产物列表可发现前后文件证据。核对不读取当前外部文件，已确认效果不重做。字段、错误和编辑原文缺失时的保证边界见[外部文件核对](operations.md#工作区外文件与命令快照i26g4c)。
