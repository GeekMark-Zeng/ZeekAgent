# CoreService 兼容性与能力接入核对

核对日期：2026-09-13。来源：[破坏性变更](../../CoreService/docs/api/breaking-changes.md)、[当前能力](../../CoreService/docs/implementation/current-capabilities.md)、设计 OpenAPI 和当前客户端源码。仅修改 StudioClient，不修改 CoreService。

## 接口与调用方式

旧客户端基线为 rc.49（149 操作／111 路径／300 模型），本次同步 rc.52（151 操作／113 路径／302 模型，76 份索引来源文档）。逐项比较 operationId、HTTP 方法和路径：旧接口没有删除、改名或改路径；新增 listProviderIntegrations、getProviderIntegration。原有幂等、ETag、固定分页及 SSE 游标规则没有变化。

| 检查项 | 发现与处理 |
|---|---|
| 生成契约与 Rust 路由 | 缺少两个目录接口；已重新生成 TypeScript、Schema、CSP 校验器和 Rust 操作表 |
| ProviderDefinition | 旧客户端拒绝 integration_id、sdk_runtime_ref 和两个新协议；已接收 rc.52 字段 |
| 协议编辑 | 原生 Gemini 配置被原生 select 显示成首项 OpenAI Chat；先复现再修复五协议选项，编辑不丢失 SDK 身份 |
| 新协议前置条件 | 保存前校验 Gemini／Ollama 对应 integration_id，以及八个 worker 类型的 SDK 引用；服务端继续执行最终验证 |
| 旧自定义端点 | 不添加必填 SDK 字段，不替换 URL、协议或模型，不批量改写已有配置及冻结运行 |
| 模型容量 | 继续使用 context_window_tokens 与 max_output_tokens；服务端仍接收旧模型输入额度，发现候选中的未知容量也保持未知 |
| 单块输出 | useRunStream 在 message.completed 后读取最终消息，不要求必须先出现 token 增量；可以处理 Groq 结构化输出完成后才返回的结果，不伪造流式进度 |
| 模型发现与连接测试 | 保持显式 Job；读取缓存不会隐式探测或调用计费模型，发现候选不等于可执行声明 |
| Agent 工具 | 不把 effective_tools 当实际运行工具白名单；24 个固定工具由 Agent 执行，没有调用不存在的通用 tools/execute 接口 |
| SSE／并发／副作用 | 原有 Rust Channel、签名游标、快照、条件更新、幂等和未知效果审核路径保留 |

## 当前能力与客户端位置

以下覆盖对应当前能力文档 2.1–2.13；接口可用、客户端入口和外部服务实测分别记录，不能将操作数量当功能完成率。

| 服务能力 | 客户端接入 | 补充与边界 |
|---|---|---|
| 本机服务／配置／数据 | Sidecar、ConnectionDialog、SettingsPage、WorkspaceSettings | 数据库离线恢复仍按停服 CLI 流程 |
| 工作区／会话／历史 | 文件夹入口、SessionFields、ConversationPage、搜索、会话树和分叉 | 归档管理，没有伪造永久删除 API |
| 调度／对话／子 Agent | Composer、运行引导／排队、问题审批、调用和阶段详情 | Plan 硬限制由服务执行，模型设置影响新轮次 |
| SSE／观测／恢复 | Rust SSE、useRunStream、RunDetails、OutputDrawer、OperationResult | 支持单块完成；真实账号及复杂恢复组合有独立验收边界 |
| 上下文／附件 | ContextPanel、消息 pin／压缩、Rust 文件上传下载 | 未提供服务端不存在的音视频／PDF 通用解析 |
| 长期记忆 | MemorySettings、Memory 资源库、Activity 索引／提取 | Agent 直接“记住”工具在服务端仍未实现 |
| 副本／文件／变更 | ChangesPanel、逐文件决策、显式应用和恢复 | Agent 工具负责文件操作，没有绕过后台授权 |
| Git／Shell／容器／网络 | 运行详情、进程、Git Job、能力诊断与设置 | Docker 镜像准备、已有 Ollama 服务与模型属于外部运行前置条件 |
| 权限／审批／未知效果 | PendingDecisions、Grants、OperationResult、JobMonitor | 审核、撤销和恢复入口保留；不放宽服务端权限 |
| Agent／Skill／Plugin | ResourceLibrary、安装预览与执行 | Extension 目前只有注册元数据，不伪装成第三方可执行插件 |
| MCP／OAuth／凭据 | MCP 专用界面、外部授权、Credential 表单 | OAuth 回调由浏览器返回 CoreService，React 不自行调用回调 |
| 工作流与调试 | WorkflowPage、图／YAML、版本、断点／单步／状态编辑 | 五类 V1 节点，不添加 Python／JS 节点 |
| 导出／Gist 分享 | 会话操作、冻结预览、Job 和产物下载 | 发布仍需显式确认，不自动发往第三方 |
| 内置 Provider／SDK | S17 单独目录与快速接入流程 | 目录没有完整模型声明；SDK 安装仅有 CLI，需要客户端本机桥接 |

逐操作入口见 [ui-operation-map.md](ui-operation-map.md)，现有功能与验收边界见 [feature-coverage.md](feature-coverage.md)。内置目录的 available 只是适配状态，不表示依赖、地址、账号和模型都已就绪；pending 项不得启用，数量不写死为接口约束。

## 验证记录

S16：先复现三个兼容失败及目录路由缺失，再更新契约和表单。18 项定向前端测试通过；补充原生前置条件和旧配置不变用例后，兼容文件 6 项通过。3 项 Node 契约、生成无漂移、TypeScript 与 580 项静态文案检查通过。完整客户端套件与实际桌面验收在 S17 集成完成后执行，避免重复全套。

S17 已完成：内置目录、模型预设、SDK 安装／检查、缓存模型发现与诊断均有实际入口。完整前端 163 项、Rust 常规 22 项通过；真实八锁检查、Groq 安装及服务引用验证、桌面 API Key 创建／凭据绑定和双主题／中文布局通过。详见 [测试说明](testing.md)和[内置 Provider 边界](builtin-providers.md)。离线数据库运维、容器镜像准备及服务端尚未实现的功能仍按表中边界保留，不宣称全部第三方账号／平台已经验证。
