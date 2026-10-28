---
status: historical
reviewed: 2026-10-13
---

# 内置命令与补全目录

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

服务实现 `GET /commands`、`POST /commands/execute` 和 `GET /catalogs/{kind}`，均位于 `/api/v1`。命令执行没有额外的权限通道，复用对应资源服务。

| 命令 | 行为与版本目标 |
|---|---|
| plan / build | 修改会话模式，expected_version 对应 Session；下一轮生效 |
| model | args.model_ref 修改会话模型，版本同 Session；实际 Provider 校验沿用创建 Run 的配置解析 |
| tree | 读取会话树 |
| fork | 返回指定消息或最后保存消息的冻结分叉预览；客户端通过 forks API 显式选择文件边界创建分叉 |
| export | 接受冻结导出 Job，默认 Markdown，支持三个格式与附件开关 |
| clear | expected_version 对应实际 Context；清理未来有效上下文，保留原始历史 |
| help | 全部命令元数据，或 args.command 指定命令 |
| agents / skills / mcp | 当前作用域的补全资源及诊断；不连接 MCP，不调用模型 |
| permissions | 查看用户/项目独立权限上限、当前会话执行模式与相关 Grant；仅供检查，实际派发仍实时判断权限 |

所有命令要求幂等键。服务先持久保存命令请求及稳定的子动作标识，再调用对应服务，最后保存统一 CommandResult。模式/模型修改的 CAS 与幂等结果同事务提交；动作已经完成但命令响应写入失败时，重试复用已完成结果。相同键与不同请求即使发生在该间隙也返回 409。错误参数不会派发动作。

补全支持 agents/models/skills/mcp/commands、query、session_id 和冻结分页。模型完整名称使用可解析的 Provider 资源 ID；所有候选保存来源、可用状态与诊断。指定会话仅含用户及当前工作区作用域；不触发网络模型发现、工具执行或连接。候选目录不意味着模型凭据已在线验证。

本模块不加载宿主 Python Extension；V1 扩展注册边界仍独立推进。

验证：17 项命令、故障间隙和补全测试，56 项新增参数/模型引用与会话/配置/上下文回归通过。只运行相关集合，未运行完整测试套件。
