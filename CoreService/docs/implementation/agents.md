# Agent 定义、来源与管理接口

[返回索引](../README.md) · [任务清单](task-list.md)

此阶段交付 Agent 目录与五个管理接口；自定义主 Agent 的运行绑定、委托执行、强制提及和验证阶段继续由 I12/I13 接入。目录中的 enabled 表示配置启用状态，不能据此推断尚未注册的 delegate_task、use_skill 或 MCP 工具已经可执行。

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

删除前检查已注册项目中的 Agent 引用。明确指向资源 ID/完整来源名的引用阻止删除；裸名引用只有在低层仍存在相同角色定义时才允许恢复到低层。自定义主 Agent 的会话绑定和工作流引用保护随对应执行入口继续接入。

effective_tools 只列当前工具注册表中存在的项，尚未接入的声明返回 unavailable_agent_tools 诊断。模型能力、执行后端、作用域指令和父级权限的实际过滤在运行绑定阶段继续完成。

## 持久化与故障

迁移 0021 增加通用资源目录与不可变版本表，并扩展原配置写入日志以支持独立资源文件。流程为准备持久意图、检查源摘要、原子文件替换或删除、事务发布资源/版本/幂等响应；写文件后退出可在启动或重试时完成数据库发布。外部编辑冲突保留用户内容，不能覆盖后继续伪报成功。

只读/启禁操作保留来源文件原始内容；显式替换 definition 才保存规范 YAML。无效的已知文件保留稳定身份与错误诊断，并允许通过新版本显式修复或删除。文件读取拒绝链接、共享 inode、重复 YAML 键和 YAML alias；单文件最多 4 MiB、每来源目录最多 256 个定义及 8 MiB 总内容。

已有 Provider 配置继续使用同一日志的原 config.yaml 路径，恢复逻辑按 resource_kind 分派，不将 Agent 意图当作 Provider 更新。运行时 OpenAPI 已新增五个操作，当前总计 83 个操作、65 条路径；完整设计规范仍为 rc.14 的 146/109/284。

新出现且无法识别的无效源文件会阻止该作用域的目录解析，避免猜测其名称并启用低层定义；其他作用域仍可读取。已知无效源可以按稳定资源 ID 修复；用户显式禁用后，即使文件修复也不会自动重新启用。
