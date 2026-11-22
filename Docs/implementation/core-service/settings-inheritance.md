---
status: current
reviewed: 2026-11-22
---

# 设置分层、作用域与恢复

## 存储与职责

用户服务配置保存在服务数据目录的 `config.yaml`，工作区覆盖保存在项目 `.zeek/config.yaml`。客户端的主题、语言、字体等仍使用本机用户偏好存储；服务连接也属于客户端全局连接。不会把本机外观、全局容量或数据库管理伪装为工作区设置。

服务层 `CoreService/src/modules/service/internal/application/settings.py` 负责读取、合并、校验、发布版本和提交原有可恢复配置变更；`domain/settings.py` 定义公共契约。执行模块的配置解析继续读取相同源文件，模型／记忆／搜索／上下文选择和已有 Run 的冻结规则不变。React 只经过 Electron 现有 HTTP 桥调用公开 API，不直接读取或写入源文件。

优先级为：内置默认 → 用户设置 → 当前工作区明确覆盖。嵌套对象按字段合并；不存在的字段继承，显式 false、合法数值及允许的 null 不被当作缺失。已接受运行继续使用其冻结配置，设置变化影响后续接受的执行。

## 可覆盖边界

`WorkspaceConfigurationPatch` 允许 `model_ref`、`execution_mode`、`memory`、`search`、`context`。其中 `memory.embedding_provider_ref` 只允许用户级配置。全局并发、验证流水线策略、数据库保留、源站准入、依赖安装及快照容量仍是用户／服务级设置。客户端在工作区视图中明确说明这些边界。

服务商不是字段合并的标量设置，而是已有资源目录中的整项定义：项目连接可覆盖同名用户资源，须显式创建并满足原权限、凭据引用、来源和激活检查。删除项目连接恢复目录中原有的用户候选，不删除用户连接或工作区项目文件。

## 读取与修改协议

`GET /api/v1/workspaces/{workspace_id}/configuration` 返回：

- `effective`：当前实际生效的合并结果。
- `inherited`：应用项目覆盖之前的用户／内置默认值。
- `overrides`：项目明确保存的可编辑字段，不混入默认填充值。
- 原有 `version`、`config_digest`、`source_layers`、`diagnostics`。

`PATCH` 保持原有嵌套部分更新，新增 `reset_fields`，例如 `{"reset_fields":["memory.top_k"]}` 删除项目中的该字段；删空的父对象随之清理。只允许当前契约内的完整字段路径或可覆盖的完整分组。未知路径、用户级字段、重复路径及同一请求同时修改／重置同一字段均拒绝，不修改源文件。不使用 null 代表通用删除，以保留显式 null 的原有含义。

客户端只提交编辑过的字段或恢复路径；从其他分类保存也不复制整份生效设置。用户默认值后续变化时，没有覆盖的项目项自动跟随，不需要再次保存。

## 并发、恢复与兼容

写入仍要求 `If-Match` 和幂等键，通过 `ConfigurationMutations` 的原子源文件写入及业务结算流程完成。外部编辑改变摘要时拒绝旧版本；中断后续办原操作，已落盘文件不会重复写。重置只处理 settings 中经过准入的指定项，其他权限、服务商、凭据引用及项目配置保持原样。

一次保存使用同一份源文件快照校验 ETag、合并修改和准备原子替换。快照中的文档与摘要取自同一批字节。若编辑器在版本检查后保存了同一文件，服务返回冲突，编辑器保存的内容仍在磁盘上。重新读取即可获得新值及其版本。

Windows 读者短暂占用待发布文件时，服务在同一写锁内重新尝试原子替换，替换阶段的累计退避最多 310 毫秒。每次尝试都会重新核对路径、现有内容摘要及访问模式。遇到期间提交的外部编辑会返回版本冲突。持续被占用时，原保存操作维持可重试状态，清理临时文件使用同样的退避上限。工作副本默认跳过根目录 `.zeek/` 中的临时配置文件，正常的 `config.yaml` 仍参与捕获。此处理针对系统报告的共享冲突和锁冲突。[Windows 错误码](https://learn.microsoft.com/windows/win32/debug/system-error-codes--0-499-) · [配置写入回归](../../../CoreService/tests/persistence/test_configuration_mutations.py) · [快照回归](../../../CoreService/tests/persistence/test_workspace_capture.py)

反复打开未变更的设置时，服务核对源文件与已发布的数据库记录，通过只读连接返回原 ETag。首次读取或源文件发生变化才进入写事务发布版本。旧 `SettingsRecord` 缺少继承信息时，服务在响应中补齐这些字段。当前数据库格式见[存储与恢复](storage-and-recovery.md)。

验证入口：`CoreService/tests/api/test_settings.py`、`test_settings_scope.py`；前端 `settings-scope.test.tsx`、`provider-settings.test.tsx`。设置页面职责见[设置导航](../studio-client/settings-navigation.md)。
