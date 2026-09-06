# CoreService 实现任务清单

[返回文档总索引](../README.md) · [实施记录](progress.md)

用户于 2026-09-06 明确授权开始实现，要求先列任务清单，每完成重要改动记录并提交。所有实现、测试、依赖、构建配置和实施文档均放在 `CoreService/`；Git 操作从 ZeekAgent 仓库根目录执行。

设计基线为 [架构](../architecture/architecture-design.md)、D01–D35、[122 项需求](../requirements/requirements-coverage.md)、[运行契约](../architecture/api-runtime-contract.md)、[存储与工作流契约](../architecture/storage-workflow-contract.md) 和 [OpenAPI](../api/openapi/README.md)。历史文档中“待授权实现”的文字描述设计阶段，本次明确授权已满足该门槛。

## 完成标准

- 每项重要改动先完成相关实现和有意义的行为测试，再更新本清单与实施记录，创建独立提交。
- 清单勾选表示该任务范围已实现并完成列明的验证，不表示整个模块、全部 API 或跨平台验收已完成。
- 接口按模块逐步交付；未实现能力不伪装成可用，不使用空返回或固定成功响应充当实现。
- 复用 LangGraph/LangChain 原生组件，不引入 Deep Agents。框架与设计不符时先核对官方 MCP 和已安装包；影响已确认产品取舍的差异再通过 grilling 提问。
- 新行为、接口和数据结构有针对性测试；修复先复现。开发运行受影响集合，完整套件仅在跨模块集成或提交准备确有必要时执行，并记录理由。
- Python 3.12 为首个验证基线；Windows、本机外部依赖及其他平台验证分别记录，不将模拟测试写成真实服务或跨平台联调已通过。

## M0：实施启动

- [x] I00 建立完整任务清单、实施记录及索引入口，记录用户实施授权。

## M1：工程与首条对话执行链

- [x] I01 建立 Python 3.12 / uv / setuptools 工程、精确锁定依赖；验证 StateGraph、create_agent、v3 流、AsyncSqliteSaver/Store、新 MCPAdapter 和受限 JSONLogic 的公开接口；增加 ruff、mypy、pytest 及构建入口。实际环境和边界见 [依赖验证](dependency-validation.md)。
- [x] I02 实现配置模型、用户数据目录、FastAPI lifespan、CLI、回环监听与 Host/Origin 限制、错误协议、健康/就绪与真实能力报告。
- [x] I03 实现 SQLAlchemy async 业务仓储、Alembic 迁移、SQLite WAL/超时、备份、CAS 版本、请求幂等、分页快照及事务事件基础。
- [x] I04 实现工作区注册、会话/轮次/消息持久化、历史与中文/英文搜索、资源读回及会话配置。轮次与消息写入由应用服务提供，HTTP 发起执行在 I05 接入。
- [ ] I05 实现服务拥有的运行队列、同会话串行、跨会话并行、取消/引导/排队、代次、持久 SSE 补发、游标过期和慢客户端处理。
  - 已完成持久事件读取、签名游标、保留边界、FastAPI 原生 SSE 编码、超时与断连释放；运行资源与订阅 HTTP 入口继续接入，整项尚未完成。
  - 已完成 Turn/Run 幂等入队、配置冻结、唯一执行槽、领取/取消/等待状态、引导与答案持久化、安全边界代次处理。后台执行器、HTTP 接入和 checkpoint 核对继续实现。
  - SSE HTTP、Run 读回与一致快照已接入，落实 D36/D37；默认保留清理、断连释放与冻结消息分页已验证。D38 的问题/输入快照与只读分页也已接入。
  - 已补充 D39 有效配置准备器：在接受时冻结具体模型/能力、预算及配置来源，校验准备期间的会话版本变化。
- [ ] I06 接入外层 StateGraph 与内层 create_agent，完成上下文准备、意图/路由、阶段事件、模型输出/公开 reasoning/用量、checkpoint 恢复的首条纵向执行链。

## M2：模型、权限与执行

- [ ] I07 实现 Provider/模型管理、OpenAI Chat/Responses 与 Anthropic Messages、发现/连接测试、fallback、输入投影、独立凭据与系统钥匙环加密。
  - 凭据创建/读回/撤销与三协议执行前置的作用域解析已接入；系统钥匙环支撑 Fernet 加密，环境引用实时读取。Provider 管理和实际模型调用继续实现。
  - 已完成 D39 五级主模型选择、受控 YAML 读取、三协议原生异步模型工厂、逐请求凭据解析与原生模型重试。运行调度接入、Provider 管理和 fallback 尚未完成。
- [ ] I08 实现三层权限与交集、Plan 写目录例外、操作指纹/副作用台账、高危逐次审批、普通 Grant、撤销、多客户端首个有效决定与恢复核对。
- [ ] I09 实现 Git worktree/非 Git 受控副本、有效未提交内容、快照、逐文件/整批审核、增删改/重命名/二进制冲突检测与应用。
- [ ] I10 实现文件/搜索/Git 工具、受控网络抓取、Tavily/Brave；验证真实路径、gitignore、重定向与目标授权。
- [ ] I11 实现本机与 Linux 容器执行器、非交互 Shell 流、超时与进程树取消、后台进程身份/查询/停止及隔离依赖诊断。
- [ ] I12 实现 Build/Plan、五类内置子 Agent、自定义 Agent 与 extends、强制 @提及、独立上下文、深度/并发约束、模型覆盖和按文件写冲突处理。
- [ ] I13 实现验证阶段、按项目规则选择 tester/reviewer/lint、最多三次修复、修复范围约束及结果/产物汇总。

## M3：会话与生态集成

- [ ] I14 实现会话树、消息分叉及对应文件快照、同执行线 checkpoint 预览/恢复、授权重校验、归档及历史保护。
- [ ] I15 实现产物存储/下载、HTML/Markdown/JSON 导出、精确内容预览与默认公开 Gist 发布、分享凭据及发布结果核对。
- [ ] I16 实现官方 Store 记忆 CRUD、namespace、关键词索引、可选 embedding、相关注入、永不遗忘、删除抑制、异步提取/去重/三次失败通知。
- [ ] I17 实现 SummarizationMiddleware 适配、轮次分层与 token 预算、pin 超限、工具消息成组合法性、压缩预览/应用/clear、上下文及子运行来源图。
- [ ] I18 实现配置来源覆盖、作用域 AGENTS、Skill frontmatter/资源校验、发现/导入/启禁、渐进激活与 use_skill 兼容工具。
- [ ] I19 实现新 MCPAdapter 的 stdio/Streamable HTTP/legacy SSE、工具发现/开关、按会话生命周期、首次确认、健康、静态认证及 OAuth/PKCE/刷新/elicitation。
- [ ] I20 实现 Plugin 本地/Git 导入、组合包严格校验、命名空间与歧义诊断、安装计划审批、独立依赖环境及失败不激活。
- [ ] I21 实现全部内置命令、补全目录、配置诊断、运行调试资料及扩展注册边界；不实现客户端。

## M4：五类 V1 工作流

- [ ] I22 实现工作流 YAML/JSON 双向转换、类型化 I/O、引用与节点校验、受限 JSONLogic、有界循环、版本不可变及 code 节点明确拒绝。
- [ ] I23 将 Agent/条件/人工审批/MCP/子图编译为原生 StateGraph，支持权限/预算继承、fan-out/reducer、失败暂停/跳过/终止和合法替代输出。
- [ ] I24 实现运行/断点/super-step/脱敏 State/显式子图调试、持久恢复、run_workflow 及对话转工作流草案确认。

## M5：完整验收与交付

- [ ] I25 完成进程重启、未知副作用核对、持久任务恢复、实时权限撤销、保留依赖保护、数据库升级和备份恢复的跨模块验收。
- [ ] I26 对齐全部 143 个 API 操作、274 个模型及 SSE 载荷；完成实现 OpenAPI 与设计规范差异检查、真实 Provider/MCP 联调及需求逐项验收。
- [ ] I27 完成 ripgrep 固定版本与许可证/来源、vendor→PATH→回退、wheel 构建、Windows/macOS/Linux 安装验证、运行/运维文档和最终交付记录。

## 需求追踪分配

此表为实施责任分配；同一需求可能依赖多项任务。原始矩阵中的 122 项 ID 保持原位与唯一性。

| 需求组 | 承接任务 |
|---|---|
| R01 核心架构与协议 | I01–I06、I26 |
| R02 对话阶段、干预与工作流 | I05–I06、I09、I12–I13、I22–I24 |
| R03 Agent 体系 | I08、I12、I18 |
| R04 Provider | I07、I16–I17 |
| R05 工作区与会话 | I04、I09、I14–I15 |
| R06 记忆 | I04、I16 |
| R07 上下文与压缩 | I06、I12、I17 |
| R08 Skill | I18 |
| R09 MCP | I08、I11、I19 |
| R10 Plugin | I20；市场与自动更新保留 V2 |
| R11 权限 | I08–I11、I23、I25 |
| R12 工具 | I10–I12、I18–I19、I24、I27 |
| R13 命令 | I21 |
| R14 扩展 | I21；V1 只提供注册边界，客户端扩展不在本服务实现 |
| R15 存储 | I03–I04、I16、I18、I25 |
| R16 错误与恢复 | I05–I08、I11、I23–I25 |
| R17 V1 交付 | I26–I27 |
| R18 V2 | 保留规划：Sim、市场/更新、C 记忆、二层委托、增量 checkpoint、压缩可视化、云同步；D29 代码节点亦属 V2 |
| A19 补充工程约束 | I02–I06、I08–I09、I11、I25–I27 |

当前进度：I00–I04 完成；下一项为 I05，其余任务尚未标记为完成。
