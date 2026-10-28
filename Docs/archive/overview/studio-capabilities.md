---
status: expired
reviewed: 2026-10-15
---

# Studio 当前能力与入口

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

本页按当前源码梳理客户端功能及入口。HTTP 方法、路径和模型数量由[规范 API 清单](../../reference/api/operations.md)维护，不在这里复制旧版本统计。界面接入、协议回归、真实服务联调和外部账号验收是不同证据，本轮文档整理没有重新执行产品验收。

## 当前功能

| 能力 | 主要入口 | 边界 |
|---|---|---|
| 服务连接与生命周期 | 顶部本地服务、设置常规 | 默认随客户端启动内置服务；外部模式限回环，外部进程不由 Studio 启停。 |
| 工作区和目录状态 | 首页打开文件夹、侧栏、设置工作区 | 复用注册目录；状态由 CoreService 检查，失效时保留历史并提供检查/关联；不自动创建空项目。 |
| 会话、历史、归档、搜索与删除 | 侧栏、对话、设置已归档会话 | 首条消息一次性创建并开始运行，标题后台生成；归档历史支持打开、恢复和删除。删除有依赖检查，受理后关闭确认弹窗；清理在后台执行，不展示已删除记录与清理计数。 |
| Build / UltraBuild | 输入框模式、设置常规默认模式 | UI Build 内部为 deepbuild；UltraBuild 按收益并行，Build 主写入者配只读专家；默认模式需保存。 |
| 任务切换与文件归属 | 输入框模式、切换状态 | 活动 UltraBuild/Build 经版本化交接；问题/未执行审批可转交新运行，未确认效果先核对；归属限定同一开发任务。 |
| 发送、引导、排队、暂停恢复 | 输入框、运行状态、待处理卡片 | 接受引导与应用分开；暂停恢复需要确认检查点；结果不确定时沿用同一请求身份，不重复首轮。 |
| 会话与工具摘要 | 主/子 Agent 会话标签 | 默认紧凑工具名、相邻活动合并、按需展开，失败可见；用户仅时间/复制，已完成 Agent 正文可预览分叉。 |
| 技能与命令 | 输入框 / 命令/技能分组、@ Agent | 上下键选择；技能标签可移除，通过 selected_skill_ids 实际加载冻结正文，不填入使用指令。 |
| 上下文与 Token | 上下文面板、底栏 | 随当前 Agent 切换；展示调用入口的 observed 输入，不能证明远端收包/成功；估算与 Provider 用量分开。 |
| 输出速率 | 底栏上下文右侧 | 随当前 Agent 切换，运行中每秒更新 3 秒窗口估算，终态显示总输出 Token／模型调用总耗时；估算标记 `≈`，缺失显示 `—`。见[统计口径](../../implementation/core-service/model-output-rates.md)。 |
| 执行轨迹 | 轨迹面板 | 仅输入/上下文组装/工具/回答；思考和通用生命周期不单列，不增加轨迹正文存储。 |
| 工作区差异与 Git | 变更面板、相关操作菜单 | 当前直接写原工作区；变更显示差异，提交/推送/拉取仍是显式操作。 |
| 权限、审批与恢复 | 输入框权限、会话卡片、Activity、检查点 | 工作区命令受隔离，外部/网络访问按具体命令审批；未知执行效果先核证，不绕过归属/版本/代次。 |
| 命令进程与产物 | 进程面板、Activity、消息附件/下载 | 真实状态和版本化停止；Rust 上传/下载，摘要与长度核验成功才替换文件。 |
| Provider 与模型 | 设置服务商与模型、模型用途、输入模型菜单 | 共用创建/编辑，凭据独立保存；窗口/能力需声明，发现不等于可执行，删除先处理引用。 |
| SDK 与云身份 | 内置接入、连接页 SDK 检查/安装 | 实际目录/平台锁决定可用性；managed 本机命令安装，external 服务自行 CLI 安装；安装不代表账号已认证。 |
| Agent / Skill / Plugin / MCP | 资源库、安装预览、会话人工问题 | 保留只读来源、覆盖、启禁、版本和目录授权；OAuth 在系统浏览器完成，外部 MCP 单独验收。 |
| 工作流与调试 | 工作流画布、文档/版本、调试器 | Agent/Branch/Approval/MCP Tool/Subgraph 五类 V1 节点；运行绑定不可变版本，支持断点/单步/检查点。 |
| 记忆与检索 | Memory 资源、记忆设置、Activity | 关键词/语义检索、提取和索引各有配置；语义检索依赖实际 embedding。 |
| 压缩、清空、导出和分享 | 上下文、会话/操作菜单、预览及 Job | 保留来源/版本/摘要校验；分享发布需明确确认和真实凭据。 |
| 外观、布局和诊断 | 设置常规、面板菜单、连接日志 | 双主题/双语言/双字体、本机字体、停靠/浮动；日志包含安全诊断，不保存明文密钥。 |

具体操作见[用户指南](../guides/studio-client.md)、[Provider 与模型](../../guides/providers-and-models.md)、[会话与面板](../../implementation/studio-client/panels-and-trace.md)；进程和数据边界见[客户端架构](../design/architecture/studio-client.md)。

## 当前范围外及验证边界

- 固定消息、常驻执行详情/Agent 任务面板和原生 inspect_workspace_directories 已移除。恢复、账本和任务记录仍由公共执行能力使用，不能按 UI 删除共用历史。
- 当前工作流未提供 V2 Python/JavaScript 节点，未提供 PTY、主口令、市场和云同步。
- Docker 需要服务依赖、引擎和镜像；离线数据库恢复属于停服 CLI，不虚构在线接口。当前数据库只支持 current-8，无自动升级旧开发库。
- 当前 Sidecar 准备链为 Windows x64。真实云账户、MCP/OAuth、额外 SDK 安装和其他 OS 需目标环境验收。
- 早期文档的 154 操作、七角色、五技能和测试数量是对应历史基线，不能代表当前完整目录或本轮测试。历次证据见[客户端实施与验证历史](../history/studio-client/implementation.md)，当前验证命令见[开发运行手册](../guides/development.md)。
