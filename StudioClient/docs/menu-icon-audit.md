# 菜单交互与图标核对

更新日期：2026-09-19，S28–S42，当前 main。范围为客户端自定义弹出菜单和选择菜单，并核对原生表单选择器的图标限制。没有修改 CoreService。

## 两处界面问题

- 面板标题栏右侧 React 宿主原先占满高度，但内部按钮未垂直居中。现在宿主使用 Flex 居中；实际浏览器测量三个面板组，按钮相对标题栏内容区的垂直偏移、图标相对按钮的水平／垂直偏移均为 0px。提示文字移除多余的冒号。
- 通用「更多操作」原先使用独立的绝对定位菜单，缺少外部点击和键盘退出处理。现在复用统一菜单组件，以 Portal 显示，使用相同圆角、颜色、阴影、图标与行间距。点击外部、切换焦点、窗口失焦、外部滚动／窗口缩放均关闭；Esc 关闭并返回触发按钮，方向键和 Enter 可执行操作。菜单内部滚动保持打开。
- 原有操作作用域、最新版本读取和 ETag 逻辑保持不变；打开菜单和关闭菜单均不发起业务请求。

## 图标分配规则

不同固定功能使用不同的完整图形。同一个功能出现在不同入口时保持同一图标；方向箭头、关闭按钮和选中勾选属于通用控件，不为每个实例随机换图标。

操作菜单使用「资源符号＋动作角标」：例如变更提案的列出、创建、查看、审阅、应用和放弃，分别使用不同动作角标。这样保留资源关联，也能区分操作。注册表覆盖全部 154 个 API 操作，其中 152 个允许出现在人工操作菜单；SSE 和授权回调仍不提供人工执行入口。rc.70 的工作区删除与会话删除分别采用文件夹／会话资源符号加删除角标。

校验同时覆盖 14 项固定菜单动作、7 个面板图标和 7 类合并目标，共 182 组固定图形。测试比较实际渲染 SVG，忽略标识属性后没有重复。运行时如果新菜单误传重复图标，会将冲突项的图标留空，不会用相同默认图标填满列表。

| 菜单类别 | 当前图标情况 | 入口 |
|---|---|---|
| 通用「更多操作」 | 150 项可见操作各有独立完整图形 | 状态栏、变更、会话、运行、活动、工作流、设置、工作区、Provider、资源库，共 12 处引用 |
| 面板操作 | 四向停靠、浮动、最大化、还原、关闭均区分；合并目标以目标组首个面板的资源符号＋合并角标区分 | 每个停靠组 |
| 检查器开关 | 右侧分栏轮廓，区分左侧会话栏 | 会话工具栏 |
| 面板布局 | 入口使用上下分区布局；7 个面板使用各自图标，恢复默认使用布局＋恢复角标 | 会话工具栏 |
| 隐藏标签列表 | 沿用各自面板图标，不使用通用标签图标 | 标签溢出按钮 |
| Agent 模式 | Build／Plan 使用不同图标；自定义项目见例外 | 输入区 |
| 模型选择 | 默认模型使用独立图标；动态项目见例外 | 输入区 |
| 运行中消息动作 | Steer／Queue 图标不同 | 输入区 |
| 工作区选择 | 全部工作区使用独立图标；动态条目显示名称／目录，不重复文件夹图标 | 左侧栏 |

## 未展示图标的项目与原因

| 项目 | 原因和处理 | 位置 |
|---|---|---|
| 动态模型条目、失效的当前模型引用 | 服务可返回任意名称，没有可靠的逐模型唯一图标；保留名称和 Provider 分组，图标位留空，不重复 CPU 图标 | ComposerSettings 的 Session model |
| 自定义主 Agent、失效的当前模式 | 名称和职责由用户定义，不能仅凭名称臆造图标；不再全部使用同一个人物图标 | ComposerSettings 的 Agent mode |
| 原生表单 select 的选项 | 当前使用系统原生 option，不支持同一套 SVG 菜单图标；保留系统选择器的文本和键盘行为，下文逐文件列出 | 工作区／资源选择、配置枚举、语言／字体等表单 |
| 动态工作区条目 | 用户任意命名，不能分配稳定且唯一的语义图标；通过目录路径区分，图标位留空 | WorkspacePicker |
| 未注册的新菜单图标或重复配置 | 默认留空；必须补充语义明确且不冲突的分配后才显示 | 共享 MenuSelect 防重复规则 |

当前固定操作菜单没有缺失图标；上述动态项目与原生表单选项是明确保留的例外，没有拿相同默认图标代替。

## 验证

- 操作菜单新增回归先复现外部点击不关闭、被父容器裁切、键盘无法选项三项失败，再修复。原有带版本操作的读回与作用域保护测试通过。
- 定向 31 项菜单／停靠／输入区用例通过；首次新测试误把 listChangeSets 的 copy_id 路径参数写成 workspace_id 查询，按现有契约修正测试后，仅重跑该测试文件 5 项并通过。
- 实际浏览器验证暗色英文、浅色中文、按钮中心、9 个变更操作图标、面板操作及面板布局图标唯一性，外部点击（包含停止事件冒泡的控件）、Esc 焦点返回、方向键／Enter 操作与草稿保留。没有调用真实服务或外部模型。
- 类型检查和 650 项中文文案覆盖检查通过。完整前端套件及安装包结果记录在 [测试记录](testing.md)。

## 操作图标清单

以下 resource 与 action 对应 `src/features/shared/MenuGlyph.tsx` 的资源／动作符号；逐操作绑定位于 `operation-icons.ts`。隐藏入口仍保留映射用于完整性校验。

| Operation | Resource | Action | Menu |
|---|---|---|---|
| getHealth | health | read | Available |
| getCapabilities | capabilities | read | Available |
| getServiceSettings | serviceSettings | read | Available |
| patchServiceSettings | serviceSettings | edit | Available |
| listWorkspaces | workspaces | list | Available |
| createWorkspace | workspaces | create | Available |
| getWorkspace | workspaces | read | Available |
| patchWorkspace | workspaces | edit | Available |
| getWorkspaceConfiguration | workspaceConfig | read | Available |
| patchWorkspaceConfiguration | workspaceConfig | edit | Available |
| importWorkspace | workspaces | import | Available |
| exportWorkspace | workspaces | export | Available |
| listSessions | sessions | list | Available |
| createSession | sessions | create | Available |
| getSession | sessions | read | Available |
| patchSession | sessions | edit | Available |
| getSessionTree | sessionTree | read | Available |
| previewFork | forks | preview | Available |
| createFork | forks | create | Available |
| listCheckpoints | checkpoints | list | Available |
| listMessages | messages | list | Available |
| getMessage | messages | read | Available |
| searchMessages | messages | search | Available |
| listTurns | turns | list | Available |
| createTurn | turns | create | Available |
| getTurn | turns | read | Available |
| listTurnRuns | runs | list | Available |
| retryTurn | turns | retry | Available |
| getRun | runs | read | Available |
| listAttempts | attempts | list | Available |
| listRunInputs | runInputs | list | Available |
| submitRunInput | runInputs | submit | Available |
| cancelRun | runs | cancel | Available |
| previewResume | checkpoints | preview | Available |
| resumeRun | runs | resume | Available |
| listInvocations | invocations | list | Available |
| getInvocation | invocations | read | Available |
| listRunQuestions | questions | list | Available |
| exportSession | sessionExport | export | Available |
| previewShare | shares | preview | Available |
| createShare | shares | create | Available |
| listRunArtifacts | artifacts | list | Available |
| uploadArtifact | artifacts | upload | Available |
| getArtifact | artifacts | read | Available |
| getArtifactContent | artifacts | content | Available |
| listRunOperations | operations | list | Available |
| getOperation | operations | read | Available |
| resolveOperation | operations | resolve | Available |
| listJobOperations | jobOperations | list | Available |
| listRunProcesses | processes | list | Available |
| getProcess | processes | read | Available |
| stopProcess | processes | stop | Available |
| getRunSnapshot | snapshots | read | Available |
| streamEvents | events | list | Not exposed |
| listApprovals | approvals | list | Available |
| getApproval | approvals | read | Available |
| decideApproval | approvals | decide | Available |
| listGrants | grants | list | Available |
| getGrant | grants | read | Available |
| revokeGrant | grants | revoke | Available |
| getWorkingCopy | workingCopy | read | Available |
| listChangeSets | changeSets | list | Available |
| createChangeSet | changeSets | create | Available |
| getChangeSet | changeSets | read | Available |
| listChangeFiles | changeFiles | list | Available |
| decideChanges | changeSets | decide | Available |
| applyChanges | changeSets | apply | Available |
| createGitOperation | gitOperations | create | Available |
| abandonChangeApply | changeSets | abandon | Available |
| listAgents | agents | list | Available |
| createAgent | agents | create | Available |
| getAgent | agents | read | Available |
| patchAgent | agents | edit | Available |
| deleteAgent | agents | delete | Available |
| listProviderIntegrations | providerIntegrations | list | Available |
| getProviderIntegration | providerIntegrations | read | Available |
| listProviders | providers | list | Available |
| createProvider | providers | create | Available |
| getProvider | providers | read | Available |
| patchProvider | providers | edit | Available |
| deleteProvider | providers | delete | Available |
| listProviderModels | models | list | Available |
| discoverProviderModels | models | discover | Available |
| testProvider | providers | test | Available |
| listSkills | skills | list | Available |
| createSkill | skills | create | Available |
| getSkill | skills | read | Available |
| patchSkill | skills | edit | Available |
| deleteSkill | skills | delete | Available |
| validateSkill | skills | validate | Available |
| planSkillImport | skills | plan | Available |
| listMcpServers | mcpServers | list | Available |
| createMcpServer | mcpServers | create | Available |
| getMcpServer | mcpServers | read | Available |
| patchMcpServer | mcpServers | edit | Available |
| deleteMcpServer | mcpServers | delete | Available |
| listMcpConnections | mcpConnections | list | Available |
| createMcpConnection | mcpConnections | create | Available |
| closeMcpConnection | mcpConnections | close | Available |
| listMcpTools | mcpTools | list | Available |
| patchMcpTool | mcpTools | edit | Available |
| createMcpAuthorization | authorizations | authorize | Available |
| getAuthorization | authorizations | read | Available |
| completeAuthorizationCallback | authorizations | callback | Not exposed |
| listWorkflows | workflows | list | Available |
| createWorkflow | workflows | create | Available |
| getWorkflow | workflows | read | Available |
| patchWorkflow | workflows | edit | Available |
| deleteWorkflow | workflows | delete | Available |
| listWorkflowVersions | workflowVersions | list | Available |
| createWorkflowVersion | workflowVersions | create | Available |
| getWorkflowVersion | workflowVersions | read | Available |
| validateWorkflow | workflows | validate | Available |
| convertWorkflow | workflows | convert | Available |
| runWorkflow | workflows | run | Available |
| listMemories | memories | list | Available |
| createMemory | memories | create | Available |
| getMemory | memories | read | Available |
| patchMemory | memories | edit | Available |
| deleteMemory | memories | delete | Available |
| searchMemories | memories | search | Available |
| listMemoryIndexJobs | memoryIndex | list | Available |
| rebuildMemoryIndex | memoryIndex | rebuild | Available |
| cancelMemoryIndexJob | memoryIndex | cancel | Available |
| listMemoryJobs | memoryJobs | list | Available |
| createCredential | credentials | create | Available |
| getCredential | credentials | read | Available |
| deleteCredential | credentials | delete | Available |
| listPlugins | plugins | list | Available |
| getPlugin | plugins | read | Available |
| patchPlugin | plugins | edit | Available |
| deletePlugin | plugins | delete | Available |
| planPluginImport | plugins | plan | Available |
| getInstallationPlan | installationPlans | read | Available |
| executeInstallationPlan | installationPlans | run | Available |
| getDebugState | debugState | read | Available |
| getBreakpoints | breakpoints | read | Available |
| setBreakpoints | breakpoints | edit | Available |
| stepWorkflow | workflows | step | Available |
| updateDebugState | debugState | edit | Available |
| getSessionContext | sessionContext | read | Available |
| getInvocationContext | invocationContext | read | Available |
| getContextPins | contextPins | read | Available |
| setContextPins | contextPins | edit | Available |
| compressContext | sessionContext | compress | Available |
| clearContext | sessionContext | clear | Available |
| listCommands | commands | list | Available |
| executeCommand | commands | run | Available |
| getCatalog | catalog | read | Available |
| getJob | jobs | read | Available |
| resumeJob | jobs | resume | Available |

S32 已将 App 侧栏工作区筛选移至自定义菜单，以下原生选择器清单同步移除该项。

## Native form selectors

| Source | Select controls |
|---|---:|
| `src/AppearanceSettings.tsx` | 4 |
| `src/features/activity/ActivityLists.tsx` | 1 |
| `src/features/changes/ChangesPanel.tsx` | 1 |
| `src/features/providers/FallbackEditor.tsx` | 1 |
| `src/features/providers/ProviderAuthentication.tsx` | 1 |
| `src/features/providers/ProviderConnection.tsx` | 1 |
| `src/features/providers/ProviderCreateFields.tsx` | 4 |
| `src/features/providers/ProviderTargetFields.tsx` | 1 |
| `src/features/providers/ReasoningFields.tsx` | 1 |
| `src/features/settings/MemorySettings.tsx` | 2 |
| `src/features/settings/ModelAssignments.tsx` | 1 |
| `src/features/settings/WorkspaceSettings.tsx` | 1 |
| `src/features/shared/ConnectionDialog.tsx` | 1 |
| `src/features/shared/SchemaFields.tsx` | 3 |
| `src/features/shared/SessionFields.tsx` | 2 |
| `src/features/workflows/WorkflowPage.tsx` | 2 |

S37：新增 getSessionTitleJob 使用 TextAa 文字标题符号＋读取角标，与会话、消息及通用 Job 图标区分，固定菜单图形查重继续通过。
