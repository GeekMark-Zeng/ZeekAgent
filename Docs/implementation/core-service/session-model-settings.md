---
status: current
reviewed: 2026-10-13
---

# 会话模型思考强度

会话可设置 `reasoning_effort`，仅覆盖当前选中的主模型配置，不修改 Provider 或其他会话。客户端通过公开 HTTP API 使用该能力，服务不依赖 StudioClient。

- `POST /api/v1/sessions` 的 `SessionFromMessage` 可指定强度，并用于首轮。
- `Session` 读取当前会话设置。`PATCH /api/v1/sessions/{id}` 仍要求最新 `If-Match`；省略强度保持原值，`null` 恢复模型配置中的默认值。
- 强度格式沿用 ModelProfile：小写字母开头，后续允许字母、数字、下划线和连字符，共 1–32 字符。`none` 是显式档位，不等于 `null`。
- 接受新 Turn 时校验主模型的 `reasoning` 与 `reasoning_effort_levels`。模型未启用思考或强度不在非空档位列表中，返回 422，错误详情标记 `field=reasoning_effort`。空档位列表表示未知，允许显式指定；实际 Provider 仍可能拒绝。
- 已接受的 Run（含排队中的 Run）保留原冻结配置。PATCH 影响之后接受的新轮次，不修改活动 Run 的参数或代次。Context 从实际请求的冻结 ModelProfile 记录强度。
- 继承主模型的子 Agent 和流程阶段继承该强度；显式选用其他模型的子 Agent、阶段以及备用模型使用各自配置，避免把某模型的档位强加给其他模型。
- 分叉复制当前会话强度。工作区资料导入沿用既有规则清除模型绑定，同时恢复模型默认强度；不把来源机器的模型选择直接用于目标机器。

当前 `current-3` 数据库在初始建表时包含可空 `reasoning_effort` 列，没有 `0036_session_reasoning` 或任何旧数据库升级流程。会话更新只改变之后接受的轮次，已接受 Run 的冻结配置不重写。

创建请求可省略此可选字段，PATCH 省略表示保持原值；这是当前接口语义。严格客户端应使用当前 rc.82 契约：160 个操作、120 条路径、327 个公开模型。rc.75 引入该字段时的数量仅属于[接口演进历史](../../reference/api/breaking-changes.md)。

验证入口：[会话思考强度测试](../../../CoreService/tests/api/test_session_reasoning.py)覆盖首轮/PATCH、模型调用参数、Context、冻结、独立会话、校验和分叉。旧升级测试已随升级链删除，不属于当前验证入口。
