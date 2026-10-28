---
status: historical
reviewed: 2026-10-13
---

# Skill 导入、Plugin 与安装计划

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

服务实现 Skill/Plugin 安装计划创建、查询、执行和 Plugin 列表、查询、启禁、移除，共 8 个 REST 操作。安装计划创建不安装依赖、不启动 MCP、不运行工作流；客户端检查计划和冻结 ZIP 后，以计划 digest、版本及幂等键提交 execute，即明确确认这份安装计划。

## 来源与冻结

- 支持绝对本地目录、单个 SKILL.md、ZIP、已上传 ZIP 产物，以及 HTTPS/SSH/file Git URL。Git 可指定分支或提交，服务冻结实际 commit 的 archive，不 checkout，不运行包内代码或仓库 hooks。SSH 保持非交互及已知主机校验。
- 包中只接收普通文件；拒绝路径穿越、链接、特殊文件、大小写目录冲突、Windows 保留名称及超限内容。Git 子模块明确拒绝。执行位参与摘要；不会恢复 setuid 等权限位。
- 返回的 archive_artifact_id 可下载实际冻结包。源目录或远端分支随后变化不会改变该计划；冲突 rename 会在计划中显示新名字，独立 Skill 的标准 name 同步修改，原目录不改写。
- 同一计划只产生一个安装 Job；源、作用域、目标、组件、依赖及包摘要参与计划绑定。未执行的过期计划拒绝执行；已接受 Job 的恢复继续使用原冻结内容。

## Plugin 格式

根目录必须包含且只包含一种 manifest：plugin.json 或 plugin.yaml。未声明字段报错；组件引用必须在包内。示例：

```yaml
schema_version: "1.0"
name: project-tools
version: "1.0.0"
description: Project tools and reusable instructions
components:
  skills:
    - skills/project-review
  mcp:
    - mcp.json
  workflows:
    - workflows/review.yaml
requirements:
  python: "3.12"
  index_url: https://pypi.org/simple
  packages: []
permissions: []
```

Skill 使用标准目录名/SKILL.md；MCP 使用既有 mcpServers 配置，显式声明传输与 stdio execution_mode。MCP 的 enabled 声明得到保留，默认 false；安装后仍通过受控连接接口启动。permissions 是供审查的声明，不会生成 Grant 或扩大 Agent 权限。

Python 依赖逐项声明 name、version、sha256 数组，数组内为允许的 wheel SHA-256。必须包含完整的传递依赖锁。包索引、完整锁和独立 Python 环境均列入计划；pip 使用 require-hashes、only-binary、isolated 和独立环境，缺失锁、哈希不符或安装失败均不激活组件。依赖环境解决依赖隔离，不宣称是代码安全沙箱；执行安全模式仍沿用服务的 trusted_local/isolated 契约。

MCP 的 command/args/cwd 可使用 `${PLUGIN_ROOT}`；`${PLUGIN_PYTHON}` 指向独立环境解释器。普通 python/python3 命令也使用该解释器，并禁用字节码缓存。env 字段继续使用系统环境变量引用，不把凭据写入包配置。安装时不导入插件 Python 模块，也不自动加载宿主 Extension。

## 发布、恢复与命名空间

先准备隐藏目录及全新的依赖环境，再保存准备记录，最后原子移动完整目录并在 Job 完成事务中发布资源。进程在移动和数据库提交之间中断时，目录身份可证明已完成移动；独立 Skill 的扫描排除尚未确认的安装，显式恢复 Job 后继续发布，不重复移动或安装已准备好的环境。

失败计划可用新计划替换。命名空间预留阻止新旧 Job 同时占用同一名称；替换完成后，旧失败 Job 不得恢复覆盖。移除 Plugin 保留历史文件和资源版本；再次导入产生新的安装及资源 ID，旧运行不会被映射到新包。保留工作流引用时，移除受引用组件会明确拒绝。

完整名采用 `plugin:<user 或 workspace_id>:<plugin-name>/<component-name>`。多个 Plugin 的同名 Skill/MCP/工作流独立存在；裸名只有唯一候选时可解析。Plugin 总开关与组件自己的开关取交集，关闭/重新启用 Plugin 不抹掉组件偏好；禁用或移除同时收束相关 MCP/OAuth 连接资源。

工作流组件以模板形式发布，GET Workflow 提供 template_document。配置依赖后可通过现有版本接口编译精确模板，再显式启用；修改模板应复制为独立工作流。包内 MCP/子工作流引用绑定当前包的资源身份，不受其他包同名对象影响。V2 code 节点仍拒绝。

MCP 使用及 Skill 资源读取前检查声明文件的完整性；包源码发生变化时拒绝执行，GET Plugin 可显示 unavailable 诊断。没有把本地依赖环境当成沙箱，也没有把未连接的 MCP 标记为已在线验证。

## 服务额度

用户级 settings.installations 可通过配置 API 修改；进程级资源在重启后采用新值。

| 字段 | 默认值 |
|---|---:|
| max_files | 10000 |
| max_file_bytes | 8 MiB |
| max_package_bytes | 64 MiB |
| max_archive_bytes | 64 MiB |
| source_timeout_seconds | 120 |
| install_timeout_seconds | 600 |
| plan_ttl_seconds | 1800 |

验证包含 75 项安装/资源/设置/升级回归、31 项 MCP/OAuth/Skill 关联回归，以及真实本地 Git 和本机包索引 wheel 安装。哈希错误、失败不激活、目录移动后的发布失败、旧任务占用、卸载重装和源文件修改均有定向验证。远端私有 Git、外部包索引和其他操作系统仍属于最终环境验收。
