---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Agent 定义、来源与管理接口

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

已交付 Agent 目录、五个管理接口、自定义主 Agent 绑定、[原生子委派与强制提及](subagents.md)；一般意图与验证阶段继续由 I13 接入。目录中的 enabled 表示配置启用状态，不能据此推断尚未注册的 use_skill 或 MCP 工具已经可执行。

## 目录与继承

内置 Build/Plan 与 code-reviewer、architect、tester、researcher、devops 以 Python 定义随包分发，Sim 保留在 V2。自定义 YAML 来源为用户数据目录的 agents/ 和项目 .zeek/agents/，只扫描直接子文件 `.yaml` / `.yml`，不额外扫描通用 Agent 路径。

同名来源按内置、用户 Zeek、项目 Zeek 覆盖。列表返回指定作用域下的有效定义；显式禁用或无效的高层定义不会被低层同名 Agent 替代。删除高层来源后，低层定义可以重新显现。同一来源层的多个同名文件产生诊断并禁用该冲突定义，不依赖遍历顺序启用其中一个。

`extends: builtin` 只从同名内置 Agent 补齐未声明字段；不继承其他用户文件。tools/skills/sub_agents 整项替换，空列表表示清空。model_ref 可以显式为 null；其他非 nullable 字段拒绝 null。旧 model 字段仅在文件读取时作为别名处理，存在不一致的 model/model_ref 时拒绝；仅启禁资源不会重写该文件的注释或旧字段。

```yaml
name: tester
type: sub
extends: builtin
model_ref: null
tools:
  - read_file
  - search_content
```

此定义只留下两项工具；未声明的系统提示、描述与权限仍来自内置 tester。读取 API 保留 extends 及字段省略，不把未声明列表变成显式空列表。V1 子 Agent 不允许声明子 Agent 或 delegate_task；同名覆盖不能改变内置 Agent 的 main/sub 角色。

## 管理接口

| 操作 | 行为 |
|---|---|
| GET /agents | 默认用户有效目录；workspace_id 加入对应项目覆盖；分页内容冻结 |
| POST /agents | 明确 write_scope，创建独立 YAML；同一幂等键返回原响应 |
| GET /agents/{id} | 稳定资源身份、来源、当前版本、已注册工具及诊断；返回 ETag |
| PATCH /agents/{id} | If-Match 校验；definition 替换该来源定义，enabled 更新显式状态 |
| DELETE /agents/{id} | If-Match 校验，仅移除可写来源文件，保留版本和审计历史 |

路径统一带 `/api/v1` 前缀。内置文件不能改写或删除，但可以保存启禁覆盖；修改内置定义时须在可写层创建覆盖。Agent 名称不用于构造未经校验的路径，API 新文件使用稳定不透明 ID 命名；改名通过新建/删除完成。

删除前检查已注册项目中的 Agent、会话模式及在途 Run 引用。明确指向资源 ID/完整来源名的引用阻止删除；裸名引用只有在低层仍存在相同角色定义时才允许恢复到低层。在途 Run 绑定来源不可删除，即使会话已为下一轮切换模式；工作流引用保护随工作流执行入口接入。Agent 的 model_ref 同时参与 Provider 删除保护。

effective_tools 只列当前工具注册表中存在的项，尚未接入的声明返回 unavailable_agent_tools 诊断。I26g4e 已补齐原先遗漏的 git_commit/git_push/git_pull/run_workflow，与既有执行接入一致；未知工具继续报告，不自动获得执行入口。实际模型工具列表还取冻结定义、实时定义、模型能力、父级限制及执行环境的交集；工具派发再检查权限，不能靠模型输出绕过。作用域指令见[Skill 与指令加载](skills.md)。

I16i 新增 `remember_memory`，固定工具共 25 个；Build 默认声明，可写自定义主 Agent 可显式选择。仅新工具版本 33 的普通主对话开放，Plan、子 Agent 和工作流不开放；权限收紧在写入前复核。参数、来源和 Store 恢复见[即时记忆写入](memory-tools.md)。

## 主 Agent 运行绑定

会话和轮次 mode 接受主 Agent 裸名、资源 ID 或完整来源名，例如 `build`、`user:explainer`。子 Agent、禁用定义或其他项目定义不能成为该会话主模式。Run 接受时冻结解析后的定义、来源版本、系统提示和模型；D39 模型选择完整使用“轮次、会话、主 Agent、工作区、服务默认”顺序。后续配置修改只影响新 Run，但禁用、移除工具及降低权限立即约束尚未派发的调用。

每次模型/工具调用重新读取当前选中来源。Agent permission 是与服务、项目限制相交的硬上限，普通审批不能扩大；内置 Build 默认 workspace_full，因此宿主原生命令需要用户显式把 Build 覆盖为 full，并仍逐次确认命令。Linux 容器命令在已配置的隔离环境中可受 workspace_full 约束。

```yaml
name: build
type: main
extends: builtin
permission: full
```

Plan 来源保持只规划语义与 `.plan/` 的 write_file 特例。Context.agent_sources 记录实际模型输入使用的 Agent 来源版本/摘要；继承内置时同时记录内置来源。来源之后改变或删除不会抹掉过去调用的审计事实。旧 Run 没有 Agent 绑定时仍沿用原冻结执行行为。

## 持久化与故障

迁移 0021 增加通用资源目录与不可变版本表，并扩展原配置写入日志以支持独立资源文件。流程为准备持久意图、检查源摘要、原子文件替换或删除、事务发布资源/版本/幂等响应；写文件后退出可在启动或重试时完成数据库发布。外部编辑冲突保留用户内容，不能覆盖后继续伪报成功。

只读/启禁操作保留来源文件原始内容；显式替换 definition 才保存规范 YAML。无效的已知文件保留稳定身份与错误诊断，并允许通过新版本显式修复或删除。文件读取拒绝链接、共享 inode、重复 YAML 键和 YAML alias；单文件最多 4 MiB、每来源目录最多 256 个定义及 8 MiB 总内容。

已有 Provider 配置继续使用同一日志的原 config.yaml 路径，恢复逻辑按 resource_kind 分派，不将 Agent 意图当作 Provider 更新。运行时 OpenAPI 已新增五个操作，当前总计 83 个操作、65 条路径；完整设计规范仍为 rc.14 的 146/109/284。

新出现且无法识别的无效源文件会阻止该作用域的目录解析，避免猜测其名称并启用低层定义；其他作用域仍可读取。已知无效源可以按稳定资源 ID 修复；用户显式禁用后，即使文件修复也不会自动重新启用。
