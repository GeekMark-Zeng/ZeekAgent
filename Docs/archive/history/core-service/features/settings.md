---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 服务与工作区配置管理

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

已实现 getServiceSettings、patchServiceSettings、getWorkspaceConfiguration、patchWorkspaceConfiguration。配置仍归用户目录或项目 `.zeek/config.yaml` 所有，数据库通过 0030 迁移记录独立配置视图版本；文件变化会使原 ETag 失效。工作区响应提供合并后的值、来源层、摘要和诊断，configuration_version 同步到 Workspace。

PATCH 按已提供的字段递归合并，未提供的嵌套字段保留；同文件中的 Provider、权限及其他配置不被删除。default_model_ref/model_ref 支持明确 null，其余配置节不接受 null。工作区不能选择 embedding Provider，也不能通过此接口提高服务级运行限制。

写入复用既有 ConfigurationMutations：先保存意图，再执行文件摘要 CAS，最后提交配置版本、事件和幂等结果。进程停在文件已写入但业务未提交的位置时，可恢复到相同响应。某个工作区来源暂不可用不会阻止其他作用域；服务设置返回对应恢复诊断。

新 Run 从已保存文件冻结配置，已接受任务保持自己的快照。并发槽、后台任务超时、导出/副本管理器和 CORS 等进程资源在重启后更新；需要重启时返回 settings_restart_required 及涉及配置节，不宣称这些资源已热更新。allowed_origins 仅接受精确本机 HTTP(S) Origin，直接修改文件也不能绕过启动校验。

创建会话未提供 mode 时读取工作区 default_agent，再回退 build；显式 mode 优先。会话的 execution_mode 仍是创建请求必填字段，客户端可用工作区配置预填。请求幂等身份保留是否显式提供参数，因此后续配置变化不改变已接受请求的结果。

验证：8 项配置生命周期测试、2 项 Origin 启动/重启测试、2 项作用域恢复测试通过；73 项会话/服务/Provider/升级/运行配置定向回归通过。未运行完整套件。

## 权限配置接口（I26g2）

服务与工作区 PATCH 均接受 permissions：automatic_level、max_level、allowed_tools，可只更新其中一项。permissions 本身不能为 null；allowed_tools=null 取消本层工具列表限制，空数组禁止全部工具，重复选择器返回 422。默认 automatic_level=workspace_full、max_level=full。

服务 GET 返回用户层设置。工作区 effective.permissions 返回项目本层设置，effective.permission_layers 分别返回 user 和 workspace，执行器逐层检查，项目 full/null 不能覆盖用户层硬上限或工具限制。它们不包含 Agent/父调用或某个已冻结 Run 的全部限制，不能作为独立执行许可。

权限变更无需重启，在下一模型/工具派发边界检查实时配置；已接受 Run 的冻结限制继续有效。收紧立即限制后续派发，放宽不能扩张既有冻结 Run。已有审批不能突破收紧后的硬限制。该接口不新增客户端配对或登录。

I26g4d（2026-09-14）补齐[配置与恢复联合验收](configuration-continuation.md)：排队任务在接受时已冻结，不随之后的 Session/Profile/clear 更改重新解析；接受过程中 Session 版本变化返回 409 且可按原幂等键重试。隔离 MCP 可写挂载在连接接受和实际启动前同时检查活动 Run 冻结权限与实时权限，后续放宽不能绕过旧只读上限。该 API 行为收紧已记入[兼容性文档](../../../reference/api/breaking-changes.md)。
