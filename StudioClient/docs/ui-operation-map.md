# 逐接口入口映射

当前契约共 154 个操作。以下是代码接入映射；真实环境验收范围见 [测试说明](testing.md)。

专用页面中没有常驻按钮的低频操作，通过相同功能区域的「更多操作」访问完整 Schema 表单；确认结果由共用 OperationResult／JobMonitor 继续处理。全部主动 CoreService 请求、响应和 SSE 均由 Rust 处理，再通过 Tauri Channel 交给 React。

| 分组 | 操作 | 方法／路径 | 客户端入口 | 状态 |
|---|---|---|---|---|
| Providers | `listProviderIntegrations` | `GET /api/v1/provider-integrations` | [内置 Provider 目录](../src/features/providers/BuiltinProviders.tsx) | 已接入 |
| Providers | `getProviderIntegration` | `GET /api/v1/provider-integrations/{integration_id}` | [目录详情／快速接入校验](../src/features/providers/ProviderCreateDialog.tsx) | 已接入 |
| Service | `getHealth` | `GET /api/v1/health` | [顶部服务连接／设置](../src/features/shared/ConnectionDialog.tsx) | 已接入 |
| Service | `getCapabilities` | `GET /api/v1/capabilities` | [顶部服务连接／设置](../src/features/shared/ConnectionDialog.tsx) | 已接入 |
| Service | `getServiceSettings` | `GET /api/v1/service/settings` | [顶部服务连接／设置](../src/features/shared/ConnectionDialog.tsx) | 已接入 |
| Service | `patchServiceSettings` | `PATCH /api/v1/service/settings` | [顶部服务连接／设置](../src/features/shared/ConnectionDialog.tsx) | 已接入 |
| Workspaces | `listWorkspaces` | `GET /api/v1/workspaces` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `createWorkspace` | `POST /api/v1/workspaces` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `getWorkspace` | `GET /api/v1/workspaces/{workspace_id}` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `patchWorkspace` | `PATCH /api/v1/workspaces/{workspace_id}` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `deleteWorkspace` | `DELETE /api/v1/workspaces/{workspace_id}` | [管理工作区 → 删除确认](../src/features/workspaces/ResourceDeleteDialog.tsx) | 已接入 |
| Workspaces | `getWorkspaceConfiguration` | `GET /api/v1/workspaces/{workspace_id}/configuration` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `patchWorkspaceConfiguration` | `PATCH /api/v1/workspaces/{workspace_id}/configuration` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `importWorkspace` | `POST /api/v1/workspaces/{workspace_id}/imports` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Workspaces | `exportWorkspace` | `POST /api/v1/workspaces/{workspace_id}/exports` | [设置 → 工作区](../src/features/settings/WorkspaceSettings.tsx) | 已接入 |
| Sessions | `listSessions` | `GET /api/v1/sessions` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Sessions | `createSessionFromMessage` | `POST /api/v1/sessions` | [首条消息输入／高级创建表单](../src/features/conversation/draft-session.ts) | 已接入；返回 session/run/title_usage/title_job_id，立即开始首轮 |
| Sessions | `getSessionTitleJob` | `GET /api/v1/sessions/{session_id}/title-job` | [独立标题观察／Context 用量／Job 详情](../src/state/use-session-title-job.ts) | 已接入；历史 404 正常，成功后读取 Session |
| Sessions | `getSession` | `GET /api/v1/sessions/{session_id}` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Sessions | `patchSession` | `PATCH /api/v1/sessions/{session_id}` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Sessions | `deleteSession` | `DELETE /api/v1/sessions/{session_id}` | [会话行／已删除会话 → 确认与清理 Job](../src/features/workspaces/ResourceDeleteDialog.tsx) | 已接入 |
| Sessions | `getSessionTree` | `GET /api/v1/sessions/{session_id}/tree` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Sessions | `previewFork` | `POST /api/v1/sessions/{session_id}/fork-previews` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Sessions | `createFork` | `POST /api/v1/sessions/{session_id}/forks` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Sessions | `listCheckpoints` | `GET /api/v1/sessions/{session_id}/checkpoints` | [会话栏／会话更多操作](../src/App.tsx) | 已接入 |
| Messages | `listMessages` | `GET /api/v1/sessions/{session_id}/messages` | [对话／搜索／消息操作](../src/features/conversation/MessageView.tsx) | 已接入 |
| Messages | `getMessage` | `GET /api/v1/messages/{message_id}` | [对话／搜索／消息操作](../src/features/conversation/MessageView.tsx) | 已接入 |
| Messages | `searchMessages` | `GET /api/v1/messages/search` | [对话／搜索／消息操作](../src/features/conversation/MessageView.tsx) | 已接入 |
| Runs | `listTurns` | `GET /api/v1/sessions/{session_id}/turns` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `createTurn` | `POST /api/v1/sessions/{session_id}/turns` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `getTurn` | `GET /api/v1/turns/{turn_id}` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `listTurnRuns` | `GET /api/v1/turns/{turn_id}/runs` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `retryTurn` | `POST /api/v1/turns/{turn_id}/runs` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `getRun` | `GET /api/v1/runs/{run_id}` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `listAttempts` | `GET /api/v1/runs/{run_id}/attempts` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `listRunInputs` | `GET /api/v1/runs/{run_id}/inputs` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `submitRunInput` | `POST /api/v1/runs/{run_id}/inputs` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `cancelRun` | `POST /api/v1/runs/{run_id}/cancel` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `previewResume` | `POST /api/v1/runs/{run_id}/resume-previews` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `resumeRun` | `POST /api/v1/runs/{run_id}/resume` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `listInvocations` | `GET /api/v1/runs/{run_id}/invocations` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Runs | `getInvocation` | `GET /api/v1/invocations/{invocation_id}` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Exports | `exportSession` | `POST /api/v1/sessions/{session_id}/exports` | [会话导出／预览确认](../src/features/shared/OperationResult.tsx) | 已接入 |
| Exports | `previewShare` | `POST /api/v1/sessions/{session_id}/share-previews` | [会话导出／预览确认](../src/features/shared/OperationResult.tsx) | 已接入 |
| Exports | `createShare` | `POST /api/v1/sessions/{session_id}/shares` | [会话导出／预览确认](../src/features/shared/OperationResult.tsx) | 已接入 |
| Artifacts | `listRunArtifacts` | `GET /api/v1/runs/{run_id}/artifacts` | [附件／产物／原生下载](../src/bridge/channel-client.ts) | 已接入 |
| Artifacts | `uploadArtifact` | `POST /api/v1/artifacts` | [附件／产物／原生下载](../src/bridge/channel-client.ts) | 已接入 |
| Artifacts | `getArtifact` | `GET /api/v1/artifacts/{artifact_id}` | [附件／产物／原生下载](../src/bridge/channel-client.ts) | 已接入 |
| Artifacts | `getArtifactContent` | `GET /api/v1/artifacts/{artifact_id}/content` | [附件／产物／原生下载](../src/bridge/channel-client.ts) | 已接入 |
| Operations | `listRunOperations` | `GET /api/v1/runs/{run_id}/operations` | [运行详情／Activity 恢复](../src/features/shared/ResourceDecisions.tsx) | 已接入 |
| Operations | `getOperation` | `GET /api/v1/operations/{operation_id}` | [运行详情／Activity 恢复](../src/features/shared/ResourceDecisions.tsx) | 已接入 |
| Operations | `resolveOperation` | `POST /api/v1/operations/{operation_id}/resolutions` | [运行详情／Activity 恢复](../src/features/shared/ResourceDecisions.tsx) | 已接入 |
| Processes | `listRunProcesses` | `GET /api/v1/runs/{run_id}/processes` | [输出 → 进程／Activity](../src/features/conversation/OutputDrawer.tsx) | 已接入 |
| Processes | `getProcess` | `GET /api/v1/processes/{process_id}` | [输出 → 进程／Activity](../src/features/conversation/OutputDrawer.tsx) | 已接入 |
| Processes | `stopProcess` | `POST /api/v1/processes/{process_id}/stop` | [输出 → 进程／Activity](../src/features/conversation/OutputDrawer.tsx) | 已接入 |
| Events | `getRunSnapshot` | `GET /api/v1/runs/{run_id}/snapshot` | [Rust 订阅／快照恢复](../src/state/use-run-stream.ts) | 已接入 |
| Events | `streamEvents` | `GET /api/v1/events` | [Rust 订阅／快照恢复](../src/state/use-run-stream.ts) | Rust 自动订阅 |
| Approvals | `listApprovals` | `GET /api/v1/approvals` | [对话审批／Activity／Grant](../src/features/conversation/PendingDecisions.tsx) | 已接入 |
| Approvals | `getApproval` | `GET /api/v1/approvals/{approval_id}` | [对话审批／Activity／Grant](../src/features/conversation/PendingDecisions.tsx) | 已接入 |
| Approvals | `decideApproval` | `POST /api/v1/approvals/{approval_id}/decisions` | [对话审批／Activity／Grant](../src/features/conversation/PendingDecisions.tsx) | 已接入 |
| Approvals | `listGrants` | `GET /api/v1/grants` | [对话审批／Activity／Grant](../src/features/conversation/PendingDecisions.tsx) | 已接入 |
| Approvals | `getGrant` | `GET /api/v1/grants/{grant_id}` | [对话审批／Activity／Grant](../src/features/conversation/PendingDecisions.tsx) | 已接入 |
| Approvals | `revokeGrant` | `DELETE /api/v1/grants/{grant_id}` | [对话审批／Activity／Grant](../src/features/conversation/PendingDecisions.tsx) | 已接入 |
| Changes | `getWorkingCopy` | `GET /api/v1/working-copies/{copy_id}` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `listChangeSets` | `GET /api/v1/working-copies/{copy_id}/changesets` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `createChangeSet` | `POST /api/v1/working-copies/{copy_id}/changesets` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `getChangeSet` | `GET /api/v1/changesets/{changeset_id}` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `listChangeFiles` | `GET /api/v1/changesets/{changeset_id}/files` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `decideChanges` | `POST /api/v1/changesets/{changeset_id}/decisions` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `applyChanges` | `POST /api/v1/changesets/{changeset_id}/apply` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Changes | `createGitOperation` | `POST /api/v1/workspaces/{workspace_id}/git-operations` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
| Agents | `listAgents` | `GET /api/v1/agents` | [资源库 → Agent](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Agents | `createAgent` | `POST /api/v1/agents` | [资源库 → Agent](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Agents | `getAgent` | `GET /api/v1/agents/{agent_id}` | [资源库 → Agent](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Agents | `patchAgent` | `PATCH /api/v1/agents/{agent_id}` | [资源库 → Agent](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Agents | `deleteAgent` | `DELETE /api/v1/agents/{agent_id}` | [资源库 → Agent](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Providers | `listProviders` | `GET /api/v1/providers` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `createProvider` | `POST /api/v1/providers` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `getProvider` | `GET /api/v1/providers/{provider_id}` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `patchProvider` | `PATCH /api/v1/providers/{provider_id}` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `deleteProvider` | `DELETE /api/v1/providers/{provider_id}` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `listProviderModels` | `GET /api/v1/providers/{provider_id}/models` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `discoverProviderModels` | `POST /api/v1/providers/{provider_id}/models/discover` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Providers | `testProvider` | `POST /api/v1/providers/{provider_id}/tests` | [设置 → 服务商与模型](../src/features/providers/ProviderSettings.tsx) | 已接入 |
| Skills | `listSkills` | `GET /api/v1/skills` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| Skills | `createSkill` | `POST /api/v1/skills` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| Skills | `getSkill` | `GET /api/v1/skills/{skill_id}` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| Skills | `patchSkill` | `PATCH /api/v1/skills/{skill_id}` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| Skills | `deleteSkill` | `DELETE /api/v1/skills/{skill_id}` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| Skills | `validateSkill` | `POST /api/v1/skills/validations` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| Skills | `planSkillImport` | `POST /api/v1/skills/import-plans` | [资源库 → Skill／安装预览](../src/features/shared/CatalogDetails.tsx) | 已接入 |
| MCP | `listMcpServers` | `GET /api/v1/mcp-servers` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `createMcpServer` | `POST /api/v1/mcp-servers` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `getMcpServer` | `GET /api/v1/mcp-servers/{server_id}` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `patchMcpServer` | `PATCH /api/v1/mcp-servers/{server_id}` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `deleteMcpServer` | `DELETE /api/v1/mcp-servers/{server_id}` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `listMcpConnections` | `GET /api/v1/mcp-servers/{server_id}/connections` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `createMcpConnection` | `POST /api/v1/mcp-servers/{server_id}/connections` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `closeMcpConnection` | `DELETE /api/v1/mcp-servers/{server_id}/connections` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `listMcpTools` | `GET /api/v1/mcp-servers/{server_id}/tools` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `patchMcpTool` | `PATCH /api/v1/mcp-tools/{tool_id}` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `createMcpAuthorization` | `POST /api/v1/mcp-servers/{server_id}/authorizations` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `getAuthorization` | `GET /api/v1/authorizations/{authorization_id}` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | 已接入 |
| MCP | `completeAuthorizationCallback` | `GET /api/v1/authorizations/{authorization_id}/callback` | [资源库 → MCP／授权](../src/features/shared/McpDetails.tsx) | CoreService 接收浏览器授权回调 |
| Workflows | `listWorkflows` | `GET /api/v1/workflows` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `createWorkflow` | `POST /api/v1/workflows` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `getWorkflow` | `GET /api/v1/workflows/{workflow_id}` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `patchWorkflow` | `PATCH /api/v1/workflows/{workflow_id}` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `deleteWorkflow` | `DELETE /api/v1/workflows/{workflow_id}` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `listWorkflowVersions` | `GET /api/v1/workflows/{workflow_id}/versions` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `createWorkflowVersion` | `POST /api/v1/workflows/{workflow_id}/versions` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `getWorkflowVersion` | `GET /api/v1/workflows/{workflow_id}/versions/{version_id}` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `validateWorkflow` | `POST /api/v1/workflow-validations` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `convertWorkflow` | `POST /api/v1/workflow-conversions` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Workflows | `runWorkflow` | `POST /api/v1/workflows/{workflow_id}/runs` | [工作流 → 画布／YAML／版本](../src/features/workflows/WorkflowPage.tsx) | 已接入 |
| Memories | `listMemories` | `GET /api/v1/memories` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `createMemory` | `POST /api/v1/memories` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `getMemory` | `GET /api/v1/memories/{memory_id}` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `patchMemory` | `PATCH /api/v1/memories/{memory_id}` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `deleteMemory` | `DELETE /api/v1/memories/{memory_id}` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `searchMemories` | `POST /api/v1/memory-search` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `listMemoryIndexJobs` | `GET /api/v1/memory-index-jobs` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `rebuildMemoryIndex` | `POST /api/v1/memory-index-jobs` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `cancelMemoryIndexJob` | `POST /api/v1/memory-index-jobs/{job_id}/cancel` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Memories | `listMemoryJobs` | `GET /api/v1/memory-extraction-jobs` | [资源库 → Memory／记忆设置／Activity](../src/features/shared/ResourceLibrary.tsx) | 已接入 |
| Credentials | `createCredential` | `POST /api/v1/credentials` | [设置 → 凭据登记／更多操作](../src/features/providers/ProviderConnection.tsx) | 已接入 |
| Credentials | `getCredential` | `GET /api/v1/credentials/{credential_id}` | [设置 → 凭据登记／更多操作](../src/features/providers/ProviderConnection.tsx) | 已接入 |
| Credentials | `deleteCredential` | `DELETE /api/v1/credentials/{credential_id}` | [设置 → 凭据登记／更多操作](../src/features/providers/ProviderConnection.tsx) | 已接入 |
| Plugins | `listPlugins` | `GET /api/v1/plugins` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Plugins | `getPlugin` | `GET /api/v1/plugins/{plugin_id}` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Plugins | `patchPlugin` | `PATCH /api/v1/plugins/{plugin_id}` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Plugins | `deletePlugin` | `DELETE /api/v1/plugins/{plugin_id}` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Plugins | `planPluginImport` | `POST /api/v1/plugins/import-plans` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Plugins | `getInstallationPlan` | `GET /api/v1/installation-plans/{plan_id}` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Plugins | `executeInstallationPlan` | `POST /api/v1/installation-plans/{plan_id}/execute` | [资源库 → Plugin／安装计划](../src/features/shared/OperationResult.tsx) | 已接入 |
| Debug | `getDebugState` | `GET /api/v1/runs/{run_id}/debug/state` | [工作流 → 调试器](../src/features/workflows/WorkflowDebugger.tsx) | 已接入 |
| Debug | `getBreakpoints` | `GET /api/v1/runs/{run_id}/debug/breakpoints` | [工作流 → 调试器](../src/features/workflows/WorkflowDebugger.tsx) | 已接入 |
| Debug | `setBreakpoints` | `PUT /api/v1/runs/{run_id}/debug/breakpoints` | [工作流 → 调试器](../src/features/workflows/WorkflowDebugger.tsx) | 已接入 |
| Debug | `stepWorkflow` | `POST /api/v1/runs/{run_id}/debug/step` | [工作流 → 调试器](../src/features/workflows/WorkflowDebugger.tsx) | 已接入 |
| Debug | `updateDebugState` | `POST /api/v1/runs/{run_id}/debug/updates` | [工作流 → 调试器](../src/features/workflows/WorkflowDebugger.tsx) | 已接入 |
| Context | `getSessionContext` | `GET /api/v1/sessions/{session_id}/context` | [上下文检查器／消息固定](../src/features/conversation/ContextPanel.tsx) | 已接入 |
| Context | `getInvocationContext` | `GET /api/v1/invocations/{invocation_id}/context` | [上下文检查器／消息固定](../src/features/conversation/ContextPanel.tsx) | 已接入 |
| Context | `getContextPins` | `GET /api/v1/sessions/{session_id}/context/pins` | [上下文检查器／消息固定](../src/features/conversation/ContextPanel.tsx) | 已接入 |
| Context | `setContextPins` | `PUT /api/v1/sessions/{session_id}/context/pins` | [上下文检查器／消息固定](../src/features/conversation/ContextPanel.tsx) | 已接入 |
| Context | `compressContext` | `POST /api/v1/sessions/{session_id}/context/compressions` | [上下文检查器／消息固定](../src/features/conversation/ContextPanel.tsx) | 已接入 |
| Context | `clearContext` | `POST /api/v1/sessions/{session_id}/context/clear` | [上下文检查器／消息固定](../src/features/conversation/ContextPanel.tsx) | 已接入 |
| Commands | `listCommands` | `GET /api/v1/commands` | [输入框命令／目录／更多操作](../src/features/conversation/Composer.tsx) | 已接入 |
| Commands | `executeCommand` | `POST /api/v1/commands/execute` | [输入框命令／目录／更多操作](../src/features/conversation/Composer.tsx) | 已接入 |
| Commands | `getCatalog` | `GET /api/v1/catalogs/{kind}` | [输入框命令／目录／更多操作](../src/features/conversation/Composer.tsx) | 已接入 |
| Jobs | `getJob` | `GET /api/v1/jobs/{job_id}` | [结果面板／Activity 后台任务](../src/features/shared/JobMonitor.tsx) | 已接入 |
| Runs | `listRunQuestions` | `GET /api/v1/runs/{run_id}/questions` | [对话／输入框／运行详情](../src/features/conversation/ConversationPage.tsx) | 已接入 |
| Operations | `listJobOperations` | `GET /api/v1/jobs/{job_id}/operations` | [运行详情／Activity 恢复](../src/features/shared/ResourceDecisions.tsx) | 已接入 |
| Jobs | `resumeJob` | `POST /api/v1/jobs/{job_id}/resume` | [结果面板／Activity 后台任务](../src/features/shared/JobMonitor.tsx) | 已接入 |
| Changes | `abandonChangeApply` | `POST /api/v1/changesets/{changeset_id}/abandon` | [变更检查器／底栏 Git](../src/features/changes/ChangesPanel.tsx) | 已接入 |
