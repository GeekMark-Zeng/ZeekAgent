# 编码行为与上下文增强

[返回索引](../README.md) · [任务清单](task-list.md)

用户于 2026-09-16 授权补强默认开发规范、项目简报、专项 Skill 与真实任务评测。目标是提升可观察的任务完成质量，不以固定 token 数作为验收门槛；服务自动化测试不等于模型任务成功率。

## CE01：输入统计口径

Context.diagnostics 中 context_token_estimate 保留原字段，新增 system_tokens、conversation_tokens、tool_names、tools_parameter_present、accounting_scope。system 与 conversation 相加等于 message_tokens；工具和 response_format 另外计入总估算。多请求批次按实际组数累计，不把 Provider 缓存/计费用量混入本地估算。

tools_parameter_present=false 表示观察器未收到工具参数，不代表实际网络请求一定没有工具；true 与空 tool_names 则表示观察到的参数没有具名工具。需结合具体 Provider 请求核对。图片仍为固定估算，不宣称计费精确。

当前测试：15 项上下文限额/诊断回归通过。API 路径/Schema 不变，新增内容均在原有开放的 diagnostic.details 中，不移除旧键。

## 后续阶段

CE02 增强版本化七角色规范；CE03 项目简报采用有界只读数据与来源记录；CE04 按需 Skill 复用现有分层覆盖；CE05 独立编码任务集与显式模型评测。阶段结果随实现补充，不预先宣称效果提升。

## 框架依据

经 docs-langchain 与 reference-langchain 核对，使用 LangChain ModelRequest.system_message/content_blocks 与 override 的官方中间件扩展点。保留 StateGraph + create_agent，不引入 Deep Agents。

- https://docs.langchain.com/oss/python/langchain/middleware/custom#dynamic-prompt
- https://reference.langchain.com/python/langchain/agents/middleware/types/ModelRequest
