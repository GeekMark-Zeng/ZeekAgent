# 会话模型思考强度（rc.75）

会话可设置 `reasoning_effort`，仅覆盖当前选中的主模型配置，不修改 Provider 或其他会话。客户端通过公开 HTTP API 使用该能力，服务不依赖 StudioClient。

- `POST /api/v1/sessions` 的 `SessionFromMessage` 可指定强度，并用于首轮。
- `Session` 读取当前会话设置。`PATCH /api/v1/sessions/{id}` 仍要求最新 `If-Match`；省略强度保持原值，`null` 恢复模型配置中的默认值。
- 强度格式沿用 ModelProfile：小写字母开头，后续允许字母、数字、下划线和连字符，共 1–32 字符。`none` 是显式档位，不等于 `null`。
- 接受新 Turn 时校验主模型的 `reasoning` 与 `reasoning_effort_levels`。模型未启用思考或强度不在非空档位列表中，返回 422，错误详情标记 `field=reasoning_effort`。空档位列表表示未知，允许显式指定；实际 Provider 仍可能拒绝。
- 已接受的 Run（含排队中的 Run）保留原冻结配置。PATCH 影响之后接受的新轮次，不修改活动 Run 的参数或代次。Context 从实际请求的冻结 ModelProfile 记录强度。
- 继承主模型的子 Agent 和流程阶段继承该强度；显式选用其他模型的子 Agent、阶段以及备用模型使用各自配置，避免把某模型的档位强加给其他模型。
- 分叉复制当前会话强度。工作区资料导入沿用既有规则清除模型绑定，同时恢复模型默认强度；不把来源机器的模型选择直接用于目标机器。

数据库迁移 `0036_session_reasoning` 新增可空列，旧会话设为 `null`，保留其已有模式、模型和权限。正常启动按既有流程先备份再升级；回滚必须恢复已验证备份。旧 Run 快照不重写。

新增响应字段和工作区导出 Schema 需要严格客户端同步 rc.75；旧创建和 PATCH 请求省略字段仍有效。154 个操作、114 条路径、316 个公开模型保持不变。

验证入口：`tests/api/test_session_reasoning.py`（首轮/PATCH、实际模型请求、Context、冻结、独立会话、校验、分叉）与 `tests/persistence/test_session_reasoning_upgrade.py`（旧数据库迁移）。
