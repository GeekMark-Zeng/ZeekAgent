---
status: current
reviewed: 2026-12-29
---

# HTTP 接口 · 243 个操作 · 196 条路径

[English](operations.md) · [接口指南](api-reference.zh-CN.md) · [字段索引](api-models.zh-CN.md) · [OpenAPI 1.0.0-rc.188](../../../contracts/api/openapi/openapi.json)

按功能查找操作。点击请求体或成功响应中的类型名查看字段。请求头、参数和错误见 OpenAPI。

[智能体](#group-agents) · [审批](#group-approvals) · [产物](#group-artifacts) · [变更](#group-changes) · [命令](#group-commands) · [上下文](#group-context) · [凭据](#group-credentials) · [调试](#group-debug) · [事件](#group-events) · [导出](#group-exports) · [HyperAgent](#group-hyperagent) · [后台作业](#group-jobs) · [MCP](#group-mcp) · [记忆](#group-memories) · [消息](#group-messages) · [操作记录](#group-operations) · [插件](#group-plugins) · [进程](#group-processes) · [服务商](#group-providers) · [任务运行](#group-runs) · [服务](#group-service) · [会话](#group-sessions) · [技能](#group-skills) · [工作流](#group-workflows) · [工作区](#group-workspaces)

<a id="group-agents"></a>

## 智能体 · 5

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listagents"></a>**listAgents**<br>`GET /api/v1/agents` | — | 200 [AgentPage](api-models.zh-CN.md#agentpage) |
| <a id="createagent"></a>**createAgent**<br>`POST /api/v1/agents` | [AgentCreate](api-models.zh-CN.md#agentcreate) | 201 [Agent](api-models.zh-CN.md#agent) |
| <a id="getagent"></a>**getAgent**<br>`GET /api/v1/agents/{agent_id}` | — | 200 [Agent](api-models.zh-CN.md#agent) |
| <a id="patchagent"></a>**patchAgent**<br>`PATCH /api/v1/agents/{agent_id}` | [AgentPatch](api-models.zh-CN.md#agentpatch) | 200 [Agent](api-models.zh-CN.md#agent) |
| <a id="deleteagent"></a>**deleteAgent**<br>`DELETE /api/v1/agents/{agent_id}` | — | 204 无正文 |

<a id="group-approvals"></a>

## 审批 · 6

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listapprovals"></a>**listApprovals**<br>`GET /api/v1/approvals` | — | 200 [ApprovalPage](api-models.zh-CN.md#approvalpage) |
| <a id="getapproval"></a>**getApproval**<br>`GET /api/v1/approvals/{approval_id}` | — | 200 [Approval](api-models.zh-CN.md#approval) |
| <a id="decideapproval"></a>**decideApproval**<br>`POST /api/v1/approvals/{approval_id}/decisions` | [ApprovalDecision](api-models.zh-CN.md#approvaldecision) | 200 [ApprovalDecisionResult](api-models.zh-CN.md#approvaldecisionresult) |
| <a id="listgrants"></a>**listGrants**<br>`GET /api/v1/grants` | — | 200 [GrantPage](api-models.zh-CN.md#grantpage) |
| <a id="getgrant"></a>**getGrant**<br>`GET /api/v1/grants/{grant_id}` | — | 200 [Grant](api-models.zh-CN.md#grant) |
| <a id="revokegrant"></a>**revokeGrant**<br>`DELETE /api/v1/grants/{grant_id}` | — | 204 无正文 |

<a id="group-artifacts"></a>

## 产物 · 4

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listrunartifacts"></a>**listRunArtifacts**<br>`GET /api/v1/runs/{run_id}/artifacts` | — | 200 [ArtifactPage](api-models.zh-CN.md#artifactpage) |
| <a id="uploadartifact"></a>**uploadArtifact**<br>`POST /api/v1/artifacts` | [ArtifactUpload](api-models.zh-CN.md#artifactupload)<br>`multipart/form-data` | 201 [Artifact](api-models.zh-CN.md#artifact) |
| <a id="getartifact"></a>**getArtifact**<br>`GET /api/v1/artifacts/{artifact_id}` | — | 200 [Artifact](api-models.zh-CN.md#artifact) |
| <a id="getartifactcontent"></a>**getArtifactContent**<br>`GET /api/v1/artifacts/{artifact_id}/content` | — | 200 `application/octet-stream`<br>206 `application/octet-stream` |

<a id="group-changes"></a>

## 变更 · 13

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="getworkingcopy"></a>**getWorkingCopy**<br>`GET /api/v1/working-copies/{copy_id}` | — | 200 [WorkingCopy](api-models.zh-CN.md#workingcopy) |
| <a id="listchangesets"></a>**listChangeSets**<br>`GET /api/v1/working-copies/{copy_id}/changesets` | — | 200 [ChangeSetPage](api-models.zh-CN.md#changesetpage) |
| <a id="createchangeset"></a>**createChangeSet**<br>`POST /api/v1/working-copies/{copy_id}/changesets` | [ChangeSetCreate](api-models.zh-CN.md#changesetcreate) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="getchangeset"></a>**getChangeSet**<br>`GET /api/v1/changesets/{changeset_id}` | — | 200 [ChangeSet](api-models.zh-CN.md#changeset) |
| <a id="listchangefiles"></a>**listChangeFiles**<br>`GET /api/v1/changesets/{changeset_id}/files` | — | 200 [ChangeFilePage](api-models.zh-CN.md#changefilepage) |
| <a id="creategitoperation"></a>**createGitOperation**<br>`POST /api/v1/workspaces/{workspace_id}/git-operations` | [GitOperationCreate](api-models.zh-CN.md#gitoperationcreate) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="getworkspacegitchanges"></a>**getWorkspaceGitChanges**<br>`GET /api/v1/workspaces/{workspace_id}/git-changes` | — | 200 [WorkspaceGitChanges](api-models.zh-CN.md#workspacegitchanges) |
| <a id="getworkspacegitdiff"></a>**getWorkspaceGitDiff**<br>`GET /api/v1/workspaces/{workspace_id}/git-diff` | — | 200 [FileChangePreview](api-models.zh-CN.md#filechangepreview) |
| <a id="getrunchanges"></a>**getRunChanges**<br>`GET /api/v1/runs/{run_id}/changes` | — | 200 [RunChanges](api-models.zh-CN.md#runchanges) |
| <a id="getrunchangediff"></a>**getRunChangeDiff**<br>`GET /api/v1/runs/{run_id}/change-diff` | — | 200 [FileChangePreview](api-models.zh-CN.md#filechangepreview) |
| <a id="getsessionfilechanges"></a>**getSessionFileChanges**<br>`GET /api/v1/sessions/{session_id}/file-changes` | — | 200 [RunChanges](api-models.zh-CN.md#runchanges) 或 `null` |
| <a id="getworkspacepreview"></a>**getWorkspacePreview**<br>`GET /api/v1/workspaces/{workspace_id}/preview` | — | 200 [WorkspacePreview](api-models.zh-CN.md#workspacepreview) |
| <a id="streamworkspacefileevents"></a>**streamWorkspaceFileEvents**<br>`GET /api/v1/workspaces/{workspace_id}/file-events` | — | 200 `text/event-stream` |

<a id="group-commands"></a>

## 命令 · 3

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listcommands"></a>**listCommands**<br>`GET /api/v1/commands` | — | 200 [CommandPage](api-models.zh-CN.md#commandpage) |
| <a id="executecommand"></a>**executeCommand**<br>`POST /api/v1/commands/execute` | [CommandExecute](api-models.zh-CN.md#commandexecute) | 200 [CommandResult](api-models.zh-CN.md#commandresult) |
| <a id="getcatalog"></a>**getCatalog**<br>`GET /api/v1/catalogs/{kind}` | — | 200 [CatalogPage](api-models.zh-CN.md#catalogpage) |

<a id="group-context"></a>

## 上下文 · 6

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="getsessioncontextwindow"></a>**getSessionContextWindow**<br>`GET /api/v1/sessions/{session_id}/context/window` | — | 200 [SessionContextWindow](api-models.zh-CN.md#sessioncontextwindow) |
| <a id="getsessioncontext"></a>**getSessionContext**<br>`GET /api/v1/sessions/{session_id}/context` | — | 200 [Context](api-models.zh-CN.md#context) |
| <a id="getinvocationcontext"></a>**getInvocationContext**<br>`GET /api/v1/invocations/{invocation_id}/context` | — | 200 [Context](api-models.zh-CN.md#context) |
| <a id="compresscontext"></a>**compressContext**<br>`POST /api/v1/sessions/{session_id}/context/compressions` | [ContextCompression](api-models.zh-CN.md#contextcompression) | 200 [CompressionResult](api-models.zh-CN.md#compressionresult) |
| <a id="clearcontext"></a>**clearContext**<br>`POST /api/v1/sessions/{session_id}/context/clear` | [ContextClear](api-models.zh-CN.md#contextclear) | 200 [ContextClearResult](api-models.zh-CN.md#contextclearresult) |
| <a id="listsessioncontexts"></a>**listSessionContexts**<br>`GET /api/v1/sessions/{session_id}/contexts` | — | 200 [ContextHistoryPage](api-models.zh-CN.md#contexthistorypage) |

<a id="group-credentials"></a>

## 凭据 · 3

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="createcredential"></a>**createCredential**<br>`POST /api/v1/credentials` | [CredentialCreate](api-models.zh-CN.md#credentialcreate) | 201 [Credential](api-models.zh-CN.md#credential) |
| <a id="getcredential"></a>**getCredential**<br>`GET /api/v1/credentials/{credential_id}` | — | 200 [Credential](api-models.zh-CN.md#credential) |
| <a id="deletecredential"></a>**deleteCredential**<br>`DELETE /api/v1/credentials/{credential_id}` | — | 204 无正文 |

<a id="group-debug"></a>

## 调试 · 5

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="getdebugstate"></a>**getDebugState**<br>`GET /api/v1/runs/{run_id}/debug/state` | — | 200 [DebugState](api-models.zh-CN.md#debugstate) |
| <a id="getbreakpoints"></a>**getBreakpoints**<br>`GET /api/v1/runs/{run_id}/debug/breakpoints` | — | 200 [BreakpointSet](api-models.zh-CN.md#breakpointset) |
| <a id="setbreakpoints"></a>**setBreakpoints**<br>`PUT /api/v1/runs/{run_id}/debug/breakpoints` | [BreakpointsUpdate](api-models.zh-CN.md#breakpointsupdate) | 200 [BreakpointSet](api-models.zh-CN.md#breakpointset) |
| <a id="stepworkflow"></a>**stepWorkflow**<br>`POST /api/v1/runs/{run_id}/debug/step` | [DebugStep](api-models.zh-CN.md#debugstep) | 202 [RunAccepted](api-models.zh-CN.md#runaccepted) |
| <a id="updatedebugstate"></a>**updateDebugState**<br>`POST /api/v1/runs/{run_id}/debug/updates` | [DebugUpdate](api-models.zh-CN.md#debugupdate) | 200 [DebugState](api-models.zh-CN.md#debugstate) |

<a id="group-events"></a>

## 事件 · 2

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="getrunsnapshot"></a>**getRunSnapshot**<br>`GET /api/v1/runs/{run_id}/snapshot` | — | 200 [RunSnapshot](api-models.zh-CN.md#runsnapshot) |
| <a id="streamevents"></a>**streamEvents**<br>`GET /api/v1/events` | — | 200 `text/event-stream` |

<a id="group-exports"></a>

## 导出 · 3

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="exportsession"></a>**exportSession**<br>`POST /api/v1/sessions/{session_id}/exports` | [ExportOptions](api-models.zh-CN.md#exportoptions) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="previewshare"></a>**previewShare**<br>`POST /api/v1/sessions/{session_id}/share-previews` | [SharePreviewCreate](api-models.zh-CN.md#sharepreviewcreate) | 201 [SharePreview](api-models.zh-CN.md#sharepreview) |
| <a id="createshare"></a>**createShare**<br>`POST /api/v1/sessions/{session_id}/shares` | [ShareCreate](api-models.zh-CN.md#sharecreate) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |

<a id="group-hyperagent"></a>

## HyperAgent · 66

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="gethyperagent"></a>**getHyperAgent**<br>`GET /api/v1/hyperagent` | — | 200 [HyperState](api-models.zh-CN.md#hyperstate) |
| <a id="updatehyperagent"></a>**updateHyperAgent**<br>`PATCH /api/v1/hyperagent` | [HyperModelPatch](api-models.zh-CN.md#hypermodelpatch) | 200 [HyperState](api-models.zh-CN.md#hyperstate) |
| <a id="listhypermemories"></a>**listHyperMemories**<br>`GET /api/v1/hyperagent/memories` | — | 200 [CoordinationMemoryPage](api-models.zh-CN.md#coordinationmemorypage) |
| <a id="gethypermemory"></a>**getHyperMemory**<br>`GET /api/v1/hyperagent/memories/{memory_id}` | — | 200 [CoordinationMemory](api-models.zh-CN.md#coordinationmemory) |
| <a id="revisehypermemory"></a>**reviseHyperMemory**<br>`POST /api/v1/hyperagent/memories/{memory_id}/revise` | [CoordinationMemoryRevision](api-models.zh-CN.md#coordinationmemoryrevision) | 200 [CoordinationMemoryReceipt](api-models.zh-CN.md#coordinationmemoryreceipt) |
| <a id="forgethypermemory"></a>**forgetHyperMemory**<br>`POST /api/v1/hyperagent/memories/{memory_id}/forget` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 200 [CoordinationMemoryReceipt](api-models.zh-CN.md#coordinationmemoryreceipt) |
| <a id="confirmhypermemory"></a>**confirmHyperMemory**<br>`POST /api/v1/hyperagent/memories/{memory_id}/confirm` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 200 [CoordinationMemoryReceipt](api-models.zh-CN.md#coordinationmemoryreceipt) |
| <a id="listhyperconversations"></a>**listHyperConversations**<br>`GET /api/v1/hyperagent/conversations` | — | 200 [HyperConversationPage](api-models.zh-CN.md#hyperconversationpage) |
| <a id="gethyperconversation"></a>**getHyperConversation**<br>`GET /api/v1/hyperagent/conversations/{conversation_id}` | — | 200 [HyperConversation](api-models.zh-CN.md#hyperconversation) |
| <a id="deletehyperconversation"></a>**deleteHyperConversation**<br>`DELETE /api/v1/hyperagent/conversations/{conversation_id}` | — | 204 无正文 |
| <a id="markhyperconversationread"></a>**markHyperConversationRead**<br>`POST /api/v1/hyperagent/conversations/{conversation_id}/read` | [HyperConversationRead](api-models.zh-CN.md#hyperconversationread) | 204 无正文 |
| <a id="listhyperconversationturns"></a>**listHyperConversationTurns**<br>`GET /api/v1/hyperagent/conversations/{conversation_id}/turns` | — | 200 [HyperConversationTurnPage](api-models.zh-CN.md#hyperconversationturnpage) |
| <a id="listhyperconversationinputs"></a>**listHyperConversationInputs**<br>`GET /api/v1/hyperagent/conversations/{conversation_id}/inputs` | — | 200 [HyperConversationInputPage](api-models.zh-CN.md#hyperconversationinputpage) |
| <a id="retryhyperconversationturn"></a>**retryHyperConversationTurn**<br>`POST /api/v1/hyperagent/conversations/{conversation_id}/turns/{turn_id}/retry` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 202 [HyperConversationReceipt](api-models.zh-CN.md#hyperconversationreceipt) |
| <a id="listhyperobjectives"></a>**listHyperObjectives**<br>`GET /api/v1/hyperagent/objectives` | — | 200 [HyperObjectivePage](api-models.zh-CN.md#hyperobjectivepage) |
| <a id="createhyperobjective"></a>**createHyperObjective**<br>`POST /api/v1/hyperagent/objectives` | [HyperInputSubmit](api-models.zh-CN.md#hyperinputsubmit) | 202 [HyperInputReceipt](api-models.zh-CN.md#hyperinputreceipt) 或 [HyperConversationReceipt](api-models.zh-CN.md#hyperconversationreceipt) |
| <a id="gethyperobjective"></a>**getHyperObjective**<br>`GET /api/v1/hyperagent/objectives/{objective_id}` | — | 200 [HyperObjectiveDetail](api-models.zh-CN.md#hyperobjectivedetail) |
| <a id="gethyperrestorereview"></a>**getHyperRestoreReview**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/restore-review` | — | 200 [HyperRestoreReview](api-models.zh-CN.md#hyperrestorereview) |
| <a id="listhyperrestorefiles"></a>**listHyperRestoreFiles**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/restore-review/tasks/{task_id}/files` | — | 200 [HyperRestoreFilePage](api-models.zh-CN.md#hyperrestorefilepage) |
| <a id="gethyperobjectivecontext"></a>**getHyperObjectiveContext**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/context` | — | 200 [HyperObjectiveContext](api-models.zh-CN.md#hyperobjectivecontext) |
| <a id="listhypercontextsources"></a>**listHyperContextSources**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/context/{receipt_id}/sources` | — | 200 [HyperContextSources](api-models.zh-CN.md#hypercontextsources) |
| <a id="listhypercontextinputpassages"></a>**listHyperContextInputPassages**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/context/{receipt_id}/inputs/{input_id}/passages` | — | 200 [HyperContextInputPassages](api-models.zh-CN.md#hypercontextinputpassages) |
| <a id="clearhyperobjectivecontext"></a>**clearHyperObjectiveContext**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/context/clear` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 200 [HyperContextClearReceipt](api-models.zh-CN.md#hypercontextclearreceipt) |
| <a id="listhyperdeliveryoutcomes"></a>**listHyperDeliveryOutcomes**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/deliveries/{delivery_id}/outcomes` | — | 200 [HyperDeliveryOutcomePage](api-models.zh-CN.md#hyperdeliveryoutcomepage) |
| <a id="listhyperrequirements"></a>**listHyperRequirements**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/requirements` | — | 200 [HyperRequirementPage](api-models.zh-CN.md#hyperrequirementpage) |
| <a id="gethyperobjectiveprogress"></a>**getHyperObjectiveProgress**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/progress` | — | 200 [HyperProgressSnapshot](api-models.zh-CN.md#hyperprogresssnapshot) |
| <a id="listhyperobjectiveinputs"></a>**listHyperObjectiveInputs**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/inputs` | — | 200 [HyperInputPage](api-models.zh-CN.md#hyperinputpage) |
| <a id="submithyperobjectiveinput"></a>**submitHyperObjectiveInput**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/inputs` | [HyperInputSubmit](api-models.zh-CN.md#hyperinputsubmit) | 202 [HyperInputReceipt](api-models.zh-CN.md#hyperinputreceipt) 或 [HyperConversationReceipt](api-models.zh-CN.md#hyperconversationreceipt) |
| <a id="pausehyperobjective"></a>**pauseHyperObjective**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/pause` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 202 [HyperObjectiveDetail](api-models.zh-CN.md#hyperobjectivedetail) |
| <a id="withdrawhyperfilehandoff"></a>**withdrawHyperFileHandoff**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/file-handoffs/{rule_id}/withdraw` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 200 [HyperFileHandoffState](api-models.zh-CN.md#hyperfilehandoffstate) |
| <a id="resumehyperobjective"></a>**resumeHyperObjective**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/resume` | [HyperResumeRequest](api-models.zh-CN.md#hyperresumerequest) | 202 [HyperObjectiveDetail](api-models.zh-CN.md#hyperobjectivedetail) |
| <a id="stophyperobjective"></a>**stopHyperObjective**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/stop` | [HyperEpochRequest](api-models.zh-CN.md#hyperepochrequest) | 202 [HyperObjectiveDetail](api-models.zh-CN.md#hyperobjectivedetail) |
| <a id="listhypertargetresolutions"></a>**listHyperTargetResolutions**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/target-resolutions` | — | 200 [HyperTargetPage](api-models.zh-CN.md#hypertargetpage) |
| <a id="resolvehypertarget"></a>**resolveHyperTarget**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/target-resolutions` | [HyperTargetLookup](api-models.zh-CN.md#hypertargetlookup) | 200 [HyperTargetResolution](api-models.zh-CN.md#hypertargetresolution) |
| <a id="listhyperadoptioncandidates"></a>**listHyperAdoptionCandidates**<br>`GET /api/v1/hyperagent/adoption-candidates` | — | 200 [HyperAdoptionPage](api-models.zh-CN.md#hyperadoptionpage) |
| <a id="adopthypertask"></a>**adoptHyperTask**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/adoptions` | [HyperTaskAdoption](api-models.zh-CN.md#hypertaskadoption) | 200 [HyperTargetResolution](api-models.zh-CN.md#hypertargetresolution) |
| <a id="answerhypertargetresolution"></a>**answerHyperTargetResolution**<br>`POST /api/v1/hyperagent/objectives/{objective_id}/target-resolutions/{resolution_id}/answer` | [HyperTargetAnswer](api-models.zh-CN.md#hypertargetanswer) | 200 [HyperTargetResolution](api-models.zh-CN.md#hypertargetresolution) |
| <a id="listhypertaskreports"></a>**listHyperTaskReports**<br>`GET /api/v1/hyperagent/tasks/{task_id}/reports` | — | 200 [HyperWorkspaceReportPage](api-models.zh-CN.md#hyperworkspacereportpage) |
| <a id="gethyperreportreview"></a>**getHyperReportReview**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/reviews/{review_id}` | — | 200 [HyperInquiryReceipt](api-models.zh-CN.md#hyperinquiryreceipt) |
| <a id="gethypernotificationpreferences"></a>**getHyperNotificationPreferences**<br>`GET /api/v1/hyperagent/notification-preferences` | — | 200 [HyperNotificationPreferences](api-models.zh-CN.md#hypernotificationpreferences) |
| <a id="updatehypernotificationpreferences"></a>**updateHyperNotificationPreferences**<br>`PATCH /api/v1/hyperagent/notification-preferences` | [HyperNotificationPreferencesPatch](api-models.zh-CN.md#hypernotificationpreferencespatch) | 200 [HyperNotificationPreferences](api-models.zh-CN.md#hypernotificationpreferences) |
| <a id="gethyperlatestprogressreport"></a>**getHyperLatestProgressReport**<br>`GET /api/v1/hyperagent/objectives/{objective_id}/latest-progress-report` | — | 200 [HyperLatestProgressReport](api-models.zh-CN.md#hyperlatestprogressreport) |
| <a id="listhypernotifications"></a>**listHyperNotifications**<br>`GET /api/v1/hyperagent/notifications` | — | 200 [HyperNotificationPage](api-models.zh-CN.md#hypernotificationpage) |
| <a id="listhypernotificationsources"></a>**listHyperNotificationSources**<br>`GET /api/v1/hyperagent/notifications/{notification_id}/sources` | — | 200 [HyperNotificationSources](api-models.zh-CN.md#hypernotificationsources) |
| <a id="markhypernotificationread"></a>**markHyperNotificationRead**<br>`POST /api/v1/hyperagent/notifications/{notification_id}/read` | [HyperNotificationRead](api-models.zh-CN.md#hypernotificationread) | 200 [HyperNotificationReadReceipt](api-models.zh-CN.md#hypernotificationreadreceipt) |
| <a id="listhypertasks"></a>**listHyperTasks**<br>`GET /api/v1/hyperagent/tasks` | — | 200 [HyperTaskPage](api-models.zh-CN.md#hypertaskpage) |
| <a id="gethypertask"></a>**getHyperTask**<br>`GET /api/v1/hyperagent/tasks/{task_id}` | — | 200 [HyperTaskDetail](api-models.zh-CN.md#hypertaskdetail) |
| <a id="listhypertaskinstructions"></a>**listHyperTaskInstructions**<br>`GET /api/v1/hyperagent/tasks/{task_id}/instructions` | — | 200 [HyperInstructionPage](api-models.zh-CN.md#hyperinstructionpage) |
| <a id="gethyperinstructionsource"></a>**getHyperInstructionSource**<br>`GET /api/v1/hyperagent/sessions/{session_id}/instructions/{message_id}/source` | — | 200 [HyperInstructionSource](api-models.zh-CN.md#hyperinstructionsource) |
| <a id="listhyperjointattempts"></a>**listHyperJointAttempts**<br>`GET /api/v1/hyperagent/tasks/{task_id}/joint-attempts` | — | 200 [HyperJointAttemptPage](api-models.zh-CN.md#hyperjointattemptpage) |
| <a id="pausehypertask"></a>**pauseHyperTask**<br>`POST /api/v1/hyperagent/tasks/{task_id}/pause` | [HyperTaskControlRequest](api-models.zh-CN.md#hypertaskcontrolrequest) | 202 [HyperTaskControlReceipt](api-models.zh-CN.md#hypertaskcontrolreceipt) |
| <a id="resumehypertask"></a>**resumeHyperTask**<br>`POST /api/v1/hyperagent/tasks/{task_id}/resume` | [HyperTaskControlRequest](api-models.zh-CN.md#hypertaskcontrolrequest) | 202 [HyperTaskControlReceipt](api-models.zh-CN.md#hypertaskcontrolreceipt) |
| <a id="stophypertask"></a>**stopHyperTask**<br>`POST /api/v1/hyperagent/tasks/{task_id}/stop` | [HyperTaskControlRequest](api-models.zh-CN.md#hypertaskcontrolrequest) | 202 [HyperTaskControlReceipt](api-models.zh-CN.md#hypertaskcontrolreceipt) |
| <a id="detachhypertask"></a>**detachHyperTask**<br>`POST /api/v1/hyperagent/tasks/{task_id}/detach` | [HyperTaskControlRequest](api-models.zh-CN.md#hypertaskcontrolrequest) | 202 [HyperTaskControlReceipt](api-models.zh-CN.md#hypertaskcontrolreceipt) |
| <a id="updatehypertaskexecutionsettings"></a>**updateHyperTaskExecutionSettings**<br>`PATCH /api/v1/hyperagent/tasks/{task_id}/execution-settings` | [HyperTaskSettingsPatch](api-models.zh-CN.md#hypertasksettingspatch) | 200 [HyperTaskSettingsReceipt](api-models.zh-CN.md#hypertasksettingsreceipt) |
| <a id="sethypertaskpriority"></a>**setHyperTaskPriority**<br>`PATCH /api/v1/hyperagent/tasks/{task_id}/priority` | [HyperTaskPriorityPatch](api-models.zh-CN.md#hypertaskprioritypatch) | 200 [HyperTaskPriorityReceipt](api-models.zh-CN.md#hypertaskpriorityreceipt) |
| <a id="listhypertaskdependencies"></a>**listHyperTaskDependencies**<br>`GET /api/v1/hyperagent/tasks/{task_id}/dependencies` | — | 200 [HyperPrerequisitePage](api-models.zh-CN.md#hyperprerequisitepage) |
| <a id="gethyperhandofffilesource"></a>**getHyperHandoffFileSource**<br>`GET /api/v1/hyperagent/tasks/{task_id}/handoffs/{handoff_id}/source` | — | 200 [HyperHandoffFileSource](api-models.zh-CN.md#hyperhandofffilesource) |
| <a id="listhyperworkspaceactivity"></a>**listHyperWorkspaceActivity**<br>`GET /api/v1/hyperagent/workspaces/{workspace_id}/activity` | — | 200 [HyperWorkspaceActivityPage](api-models.zh-CN.md#hyperworkspaceactivitypage) |
| <a id="gethyperworkspaceprofile"></a>**getHyperWorkspaceProfile**<br>`GET /api/v1/hyperagent/workspaces/{workspace_id}/profile` | — | 200 [HyperWorkspaceProfileReview](api-models.zh-CN.md#hyperworkspaceprofilereview) |
| <a id="decidehyperworkspacepurpose"></a>**decideHyperWorkspacePurpose**<br>`POST /api/v1/hyperagent/workspaces/{workspace_id}/profile/suggestions/{suggestion_id}/decide` | [HyperPurposeDecision](api-models.zh-CN.md#hyperpurposedecision) | 200 [HyperPurposeDecisionReceipt](api-models.zh-CN.md#hyperpurposedecisionreceipt) |
| <a id="ensurehyperworkspace"></a>**ensureHyperWorkspace**<br>`POST /api/v1/hyperagent/workspace-registrations` | [HyperWorkspaceRegistration](api-models.zh-CN.md#hyperworkspaceregistration) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="listhyperworkspaces"></a>**listHyperWorkspaces**<br>`GET /api/v1/hyperagent/workspaces` | — | 200 [HyperWorkspacePage](api-models.zh-CN.md#hyperworkspacepage) |
| <a id="gethyperworkspacepolicy"></a>**getHyperWorkspacePolicy**<br>`GET /api/v1/workspaces/{workspace_id}/hyperagent-policy` | — | 200 [HyperWorkspacePolicy](api-models.zh-CN.md#hyperworkspacepolicy) |
| <a id="updatehyperworkspacepolicy"></a>**updateHyperWorkspacePolicy**<br>`PATCH /api/v1/workspaces/{workspace_id}/hyperagent-policy` | [HyperWorkspacePolicyPatch](api-models.zh-CN.md#hyperworkspacepolicypatch) | 200 [HyperWorkspacePolicy](api-models.zh-CN.md#hyperworkspacepolicy) |
| <a id="listhyperagents"></a>**listHyperAgents**<br>`GET /api/v1/hyperagent/agents` | — | 200 [HyperAgentPage](api-models.zh-CN.md#hyperagentpage) |

<a id="group-jobs"></a>

## 后台作业 · 3

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="getsessiontitlejob"></a>**getSessionTitleJob**<br>`GET /api/v1/sessions/{session_id}/title-job` | — | 200 [Job](api-models.zh-CN.md#job) |
| <a id="getjob"></a>**getJob**<br>`GET /api/v1/jobs/{job_id}` | — | 200 [Job](api-models.zh-CN.md#job) |
| <a id="resumejob"></a>**resumeJob**<br>`POST /api/v1/jobs/{job_id}/resume` | [JobResume](api-models.zh-CN.md#jobresume) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |

<a id="group-mcp"></a>

## MCP · 13

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listmcpservers"></a>**listMcpServers**<br>`GET /api/v1/mcp-servers` | — | 200 [McpServerPage](api-models.zh-CN.md#mcpserverpage) |
| <a id="createmcpserver"></a>**createMcpServer**<br>`POST /api/v1/mcp-servers` | [McpServerCreate](api-models.zh-CN.md#mcpservercreate) | 201 [McpServer](api-models.zh-CN.md#mcpserver) |
| <a id="getmcpserver"></a>**getMcpServer**<br>`GET /api/v1/mcp-servers/{server_id}` | — | 200 [McpServer](api-models.zh-CN.md#mcpserver) |
| <a id="patchmcpserver"></a>**patchMcpServer**<br>`PATCH /api/v1/mcp-servers/{server_id}` | [McpServerPatch](api-models.zh-CN.md#mcpserverpatch) | 200 [McpServer](api-models.zh-CN.md#mcpserver) |
| <a id="deletemcpserver"></a>**deleteMcpServer**<br>`DELETE /api/v1/mcp-servers/{server_id}` | — | 204 无正文 |
| <a id="listmcpconnections"></a>**listMcpConnections**<br>`GET /api/v1/mcp-servers/{server_id}/connections` | — | 200 [McpConnectionPage](api-models.zh-CN.md#mcpconnectionpage) |
| <a id="createmcpconnection"></a>**createMcpConnection**<br>`POST /api/v1/mcp-servers/{server_id}/connections` | [McpConnectionCreate](api-models.zh-CN.md#mcpconnectioncreate) | 201 [McpConnection](api-models.zh-CN.md#mcpconnection) |
| <a id="closemcpconnection"></a>**closeMcpConnection**<br>`DELETE /api/v1/mcp-servers/{server_id}/connections` | — | 204 无正文 |
| <a id="listmcptools"></a>**listMcpTools**<br>`GET /api/v1/mcp-servers/{server_id}/tools` | — | 200 [McpToolPage](api-models.zh-CN.md#mcptoolpage) |
| <a id="patchmcptool"></a>**patchMcpTool**<br>`PATCH /api/v1/mcp-tools/{tool_id}` | [McpToolPatch](api-models.zh-CN.md#mcptoolpatch) | 200 [McpTool](api-models.zh-CN.md#mcptool) |
| <a id="createmcpauthorization"></a>**createMcpAuthorization**<br>`POST /api/v1/mcp-servers/{server_id}/authorizations` | [AuthorizationCreate](api-models.zh-CN.md#authorizationcreate) | 201 [Authorization](api-models.zh-CN.md#authorization) |
| <a id="getauthorization"></a>**getAuthorization**<br>`GET /api/v1/authorizations/{authorization_id}` | — | 200 [Authorization](api-models.zh-CN.md#authorization) |
| <a id="completeauthorizationcallback"></a>**completeAuthorizationCallback**<br>`GET /api/v1/authorizations/{authorization_id}/callback` | — | 200 [OAuthCallbackResult](api-models.zh-CN.md#oauthcallbackresult) |

<a id="group-memories"></a>

## 记忆 · 10

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listmemories"></a>**listMemories**<br>`GET /api/v1/memories` | — | 200 [MemoryPage](api-models.zh-CN.md#memorypage) |
| <a id="creatememory"></a>**createMemory**<br>`POST /api/v1/memories` | [MemoryCreate](api-models.zh-CN.md#memorycreate) | 201 [Memory](api-models.zh-CN.md#memory) |
| <a id="getmemory"></a>**getMemory**<br>`GET /api/v1/memories/{memory_id}` | — | 200 [Memory](api-models.zh-CN.md#memory) |
| <a id="patchmemory"></a>**patchMemory**<br>`PATCH /api/v1/memories/{memory_id}` | [MemoryPatch](api-models.zh-CN.md#memorypatch) | 200 [Memory](api-models.zh-CN.md#memory) |
| <a id="deletememory"></a>**deleteMemory**<br>`DELETE /api/v1/memories/{memory_id}` | — | 204 无正文 |
| <a id="searchmemories"></a>**searchMemories**<br>`POST /api/v1/memory-search` | [MemorySearch](api-models.zh-CN.md#memorysearch) | 200 [MemorySearchResult](api-models.zh-CN.md#memorysearchresult) |
| <a id="listmemoryindexjobs"></a>**listMemoryIndexJobs**<br>`GET /api/v1/memory-index-jobs` | — | 200 [JobPage](api-models.zh-CN.md#jobpage) |
| <a id="rebuildmemoryindex"></a>**rebuildMemoryIndex**<br>`POST /api/v1/memory-index-jobs` | [IndexRebuild](api-models.zh-CN.md#indexrebuild) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="cancelmemoryindexjob"></a>**cancelMemoryIndexJob**<br>`POST /api/v1/memory-index-jobs/{job_id}/cancel` | [IndexRebuildCancel](api-models.zh-CN.md#indexrebuildcancel) | 200 [Job](api-models.zh-CN.md#job) |
| <a id="listmemoryjobs"></a>**listMemoryJobs**<br>`GET /api/v1/memory-extraction-jobs` | — | 200 [JobPage](api-models.zh-CN.md#jobpage) |

<a id="group-messages"></a>

## 消息 · 3

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listmessages"></a>**listMessages**<br>`GET /api/v1/sessions/{session_id}/messages` | — | 200 [MessagePage](api-models.zh-CN.md#messagepage) |
| <a id="getmessage"></a>**getMessage**<br>`GET /api/v1/messages/{message_id}` | — | 200 [Message](api-models.zh-CN.md#message) |
| <a id="searchmessages"></a>**searchMessages**<br>`GET /api/v1/messages/search` | — | 200 [MessageHitPage](api-models.zh-CN.md#messagehitpage) |

<a id="group-operations"></a>

## 操作记录 · 6

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listrunoperations"></a>**listRunOperations**<br>`GET /api/v1/runs/{run_id}/operations` | — | 200 [OperationPage](api-models.zh-CN.md#operationpage) |
| <a id="listrununknownoperations"></a>**listRunUnknownOperations**<br>`GET /api/v1/sessions/{session_id}/runs/{run_id}/unknown-operations` | — | 200 [UnknownOperationPage](api-models.zh-CN.md#unknownoperationpage) |
| <a id="getrununknownoperation"></a>**getRunUnknownOperation**<br>`GET /api/v1/sessions/{session_id}/runs/{run_id}/unknown-operations/{operation_id}` | — | 200 [Operation](api-models.zh-CN.md#operation) |
| <a id="getoperation"></a>**getOperation**<br>`GET /api/v1/operations/{operation_id}` | — | 200 [Operation](api-models.zh-CN.md#operation) |
| <a id="resolveoperation"></a>**resolveOperation**<br>`POST /api/v1/operations/{operation_id}/resolutions` | [OperationResolution](api-models.zh-CN.md#operationresolution) | 200 [Operation](api-models.zh-CN.md#operation) |
| <a id="listjoboperations"></a>**listJobOperations**<br>`GET /api/v1/jobs/{job_id}/operations` | — | 200 [OperationPage](api-models.zh-CN.md#operationpage) |

<a id="group-plugins"></a>

## 插件 · 7

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listplugins"></a>**listPlugins**<br>`GET /api/v1/plugins` | — | 200 [PluginPage](api-models.zh-CN.md#pluginpage) |
| <a id="getplugin"></a>**getPlugin**<br>`GET /api/v1/plugins/{plugin_id}` | — | 200 [Plugin](api-models.zh-CN.md#plugin) |
| <a id="patchplugin"></a>**patchPlugin**<br>`PATCH /api/v1/plugins/{plugin_id}` | [PluginPatch](api-models.zh-CN.md#pluginpatch) | 200 [Plugin](api-models.zh-CN.md#plugin) |
| <a id="deleteplugin"></a>**deletePlugin**<br>`DELETE /api/v1/plugins/{plugin_id}` | — | 204 无正文 |
| <a id="planpluginimport"></a>**planPluginImport**<br>`POST /api/v1/plugins/import-plans` | [ImportPlanCreate](api-models.zh-CN.md#importplancreate) | 201 [InstallationPlan](api-models.zh-CN.md#installationplan) |
| <a id="getinstallationplan"></a>**getInstallationPlan**<br>`GET /api/v1/installation-plans/{plan_id}` | — | 200 [InstallationPlan](api-models.zh-CN.md#installationplan) |
| <a id="executeinstallationplan"></a>**executeInstallationPlan**<br>`POST /api/v1/installation-plans/{plan_id}/execute` | [InstallationExecute](api-models.zh-CN.md#installationexecute) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |

<a id="group-processes"></a>

## 进程 · 4

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listrunprocesses"></a>**listRunProcesses**<br>`GET /api/v1/runs/{run_id}/processes` | — | 200 [ProcessPage](api-models.zh-CN.md#processpage) |
| <a id="getprocess"></a>**getProcess**<br>`GET /api/v1/processes/{process_id}` | — | 200 [Process](api-models.zh-CN.md#process) |
| <a id="listprocessbrowserscreenshots"></a>**listProcessBrowserScreenshots**<br>`GET /api/v1/processes/{process_id}/browser-screenshots` | — | 200 [BrowserScreenshots](api-models.zh-CN.md#browserscreenshots) |
| <a id="stopprocess"></a>**stopProcess**<br>`POST /api/v1/processes/{process_id}/stop` | [ProcessStop](api-models.zh-CN.md#processstop) | 202 [Process](api-models.zh-CN.md#process) |

<a id="group-providers"></a>

## 服务商 · 12

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listproviderintegrations"></a>**listProviderIntegrations**<br>`GET /api/v1/provider-integrations` | — | 200 [ProviderIntegrationCatalog](api-models.zh-CN.md#providerintegrationcatalog) |
| <a id="getproviderintegration"></a>**getProviderIntegration**<br>`GET /api/v1/provider-integrations/{integration_id}` | — | 200 [ProviderIntegration](api-models.zh-CN.md#providerintegration) |
| <a id="listproviders"></a>**listProviders**<br>`GET /api/v1/providers` | — | 200 [ProviderPage](api-models.zh-CN.md#providerpage) |
| <a id="createprovider"></a>**createProvider**<br>`POST /api/v1/providers` | [ProviderCreate](api-models.zh-CN.md#providercreate) | 201 [Provider](api-models.zh-CN.md#provider) |
| <a id="getprovider"></a>**getProvider**<br>`GET /api/v1/providers/{provider_id}` | — | 200 [Provider](api-models.zh-CN.md#provider) |
| <a id="patchprovider"></a>**patchProvider**<br>`PATCH /api/v1/providers/{provider_id}` | [ProviderPatch](api-models.zh-CN.md#providerpatch) | 200 [Provider](api-models.zh-CN.md#provider) |
| <a id="deleteprovider"></a>**deleteProvider**<br>`DELETE /api/v1/providers/{provider_id}` | — | 204 无正文 |
| <a id="listprovidermodels"></a>**listProviderModels**<br>`GET /api/v1/providers/{provider_id}/models` | — | 200 [ModelPage](api-models.zh-CN.md#modelpage) |
| <a id="discoverprovidermodels"></a>**discoverProviderModels**<br>`POST /api/v1/providers/{provider_id}/models/discover` | [ModelDiscover](api-models.zh-CN.md#modeldiscover) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="testprovider"></a>**testProvider**<br>`POST /api/v1/providers/{provider_id}/tests` | [ProviderTest](api-models.zh-CN.md#providertest) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="previewproviderscopemigration"></a>**previewProviderScopeMigration**<br>`POST /api/v1/providers/{provider_id}/scope-preview` | [ProviderScopeTarget](api-models.zh-CN.md#providerscopetarget) | 200 [ProviderScopePreview](api-models.zh-CN.md#providerscopepreview) |
| <a id="migrateproviderscope"></a>**migrateProviderScope**<br>`POST /api/v1/providers/{provider_id}/scope` | [ProviderScopeMigration](api-models.zh-CN.md#providerscopemigration) | 200 [ProviderScopeMigrationResult](api-models.zh-CN.md#providerscopemigrationresult) |

<a id="group-runs"></a>

## 任务运行 · 24

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listturns"></a>**listTurns**<br>`GET /api/v1/sessions/{session_id}/turns` | — | 200 [TurnPage](api-models.zh-CN.md#turnpage) |
| <a id="createturn"></a>**createTurn**<br>`POST /api/v1/sessions/{session_id}/turns` | [TurnCreate](api-models.zh-CN.md#turncreate) | 202 [RunAccepted](api-models.zh-CN.md#runaccepted) |
| <a id="getturn"></a>**getTurn**<br>`GET /api/v1/turns/{turn_id}` | — | 200 [Turn](api-models.zh-CN.md#turn) |
| <a id="listsessionruns"></a>**listSessionRuns**<br>`GET /api/v1/sessions/{session_id}/runs` | — | 200 [RunPage](api-models.zh-CN.md#runpage) |
| <a id="listturnruns"></a>**listTurnRuns**<br>`GET /api/v1/turns/{turn_id}/runs` | — | 200 [RunPage](api-models.zh-CN.md#runpage) |
| <a id="retryturn"></a>**retryTurn**<br>`POST /api/v1/turns/{turn_id}/runs` | [TurnRetry](api-models.zh-CN.md#turnretry) | 202 [RunAccepted](api-models.zh-CN.md#runaccepted) |
| <a id="getrun"></a>**getRun**<br>`GET /api/v1/runs/{run_id}` | — | 200 [Run](api-models.zh-CN.md#run) |
| <a id="listattempts"></a>**listAttempts**<br>`GET /api/v1/runs/{run_id}/attempts` | — | 200 [AttemptPage](api-models.zh-CN.md#attemptpage) |
| <a id="getrunoutputrate"></a>**getRunOutputRate**<br>`GET /api/v1/runs/{run_id}/output-rate` | — | 200 [OutputRate](api-models.zh-CN.md#outputrate) |
| <a id="getrunmetrics"></a>**getRunMetrics**<br>`GET /api/v1/runs/{run_id}/metrics` | — | 200 [RunMetrics](api-models.zh-CN.md#runmetrics) |
| <a id="listruninputs"></a>**listRunInputs**<br>`GET /api/v1/runs/{run_id}/inputs` | — | 200 [RunInputPage](api-models.zh-CN.md#runinputpage) |
| <a id="submitruninput"></a>**submitRunInput**<br>`POST /api/v1/runs/{run_id}/inputs` | [RunInputCreate](api-models.zh-CN.md#runinputcreate) | 202 [RunInput](api-models.zh-CN.md#runinput) |
| <a id="cancelrun"></a>**cancelRun**<br>`POST /api/v1/runs/{run_id}/cancel` | [RunCancel](api-models.zh-CN.md#runcancel) | 202 [RunAccepted](api-models.zh-CN.md#runaccepted) |
| <a id="previewresume"></a>**previewResume**<br>`POST /api/v1/runs/{run_id}/resume-previews` | [ResumePreviewCreate](api-models.zh-CN.md#resumepreviewcreate) | 201 [ResumePreview](api-models.zh-CN.md#resumepreview) |
| <a id="resumerun"></a>**resumeRun**<br>`POST /api/v1/runs/{run_id}/resume` | [RunResume](api-models.zh-CN.md#runresume) | 202 [RunAccepted](api-models.zh-CN.md#runaccepted) |
| <a id="listinvocations"></a>**listInvocations**<br>`GET /api/v1/runs/{run_id}/invocations` | — | 200 [InvocationPage](api-models.zh-CN.md#invocationpage) |
| <a id="getinvocation"></a>**getInvocation**<br>`GET /api/v1/invocations/{invocation_id}` | — | 200 [Invocation](api-models.zh-CN.md#invocation) |
| <a id="listrunquestions"></a>**listRunQuestions**<br>`GET /api/v1/runs/{run_id}/questions` | — | 200 [RunQuestionPage](api-models.zh-CN.md#runquestionpage) |
| <a id="listsessiondevelopments"></a>**listSessionDevelopments**<br>`GET /api/v1/sessions/{session_id}/developments` | — | 200 [DevelopmentPage](api-models.zh-CN.md#developmentpage) |
| <a id="abandondevelopment"></a>**abandonDevelopment**<br>`POST /api/v1/developments/{development_id}/abandon` | [DevelopmentAbandon](api-models.zh-CN.md#developmentabandon) | 200 [Development](api-models.zh-CN.md#development) |
| <a id="listagenttasks"></a>**listAgentTasks**<br>`GET /api/v1/developments/{development_id}/agent-tasks` | — | 200 [AgentTaskPage](api-models.zh-CN.md#agenttaskpage) |
| <a id="listagenttaskmessages"></a>**listAgentTaskMessages**<br>`GET /api/v1/agent-tasks/{task_id}/messages` | — | 200 [AgentTaskMessagePage](api-models.zh-CN.md#agenttaskmessagepage) |
| <a id="sendagenttaskmessage"></a>**sendAgentTaskMessage**<br>`POST /api/v1/agent-tasks/{task_id}/messages` | [AgentTaskMessageCreate](api-models.zh-CN.md#agenttaskmessagecreate) | 200 [AgentTaskMessage](api-models.zh-CN.md#agenttaskmessage) |
| <a id="cancelagenttask"></a>**cancelAgentTask**<br>`POST /api/v1/agent-tasks/{task_id}/cancel` | [AgentTaskCancel](api-models.zh-CN.md#agenttaskcancel) | 200 [AgentTask](api-models.zh-CN.md#agenttask) |

<a id="group-service"></a>

## 服务 · 4

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="gethealth"></a>**getHealth**<br>`GET /api/v1/health` | — | 200 [Health](api-models.zh-CN.md#health) |
| <a id="getcapabilities"></a>**getCapabilities**<br>`GET /api/v1/capabilities` | — | 200 [Capabilities](api-models.zh-CN.md#capabilities) |
| <a id="getservicesettings"></a>**getServiceSettings**<br>`GET /api/v1/service/settings` | — | 200 [ServiceSettings](api-models.zh-CN.md#servicesettings) |
| <a id="patchservicesettings"></a>**patchServiceSettings**<br>`PATCH /api/v1/service/settings` | [SettingsPatch](api-models.zh-CN.md#settingspatch) | 200 [ServiceSettings](api-models.zh-CN.md#servicesettings) |

<a id="group-sessions"></a>

## 会话 · 12

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listsessions"></a>**listSessions**<br>`GET /api/v1/sessions` | — | 200 [SessionPage](api-models.zh-CN.md#sessionpage) |
| <a id="createsessionfrommessage"></a>**createSessionFromMessage**<br>`POST /api/v1/sessions` | [SessionFromMessage](api-models.zh-CN.md#sessionfrommessage) | 201 [SessionStarted](api-models.zh-CN.md#sessionstarted) |
| <a id="getsession"></a>**getSession**<br>`GET /api/v1/sessions/{session_id}` | — | 200 [Session](api-models.zh-CN.md#session) |
| <a id="patchsession"></a>**patchSession**<br>`PATCH /api/v1/sessions/{session_id}` | [SessionPatch](api-models.zh-CN.md#sessionpatch) | 200 [Session](api-models.zh-CN.md#session) |
| <a id="deletesession"></a>**deleteSession**<br>`DELETE /api/v1/sessions/{session_id}` | — | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="getsessionactivity"></a>**getSessionActivity**<br>`GET /api/v1/sessions/{session_id}/activity` | — | 200 [SessionActivity](api-models.zh-CN.md#sessionactivity) |
| <a id="stopsession"></a>**stopSession**<br>`POST /api/v1/sessions/{session_id}/stop` | [SessionStop](api-models.zh-CN.md#sessionstop) | 202 [SessionActivity](api-models.zh-CN.md#sessionactivity) |
| <a id="getsessiontree"></a>**getSessionTree**<br>`GET /api/v1/sessions/{session_id}/tree` | — | 200 [SessionTree](api-models.zh-CN.md#sessiontree) |
| <a id="previewfork"></a>**previewFork**<br>`POST /api/v1/sessions/{session_id}/fork-previews` | [ForkPreviewCreate](api-models.zh-CN.md#forkpreviewcreate) | 201 [ForkPreview](api-models.zh-CN.md#forkpreview) |
| <a id="createfork"></a>**createFork**<br>`POST /api/v1/sessions/{session_id}/forks` | [ForkCreate](api-models.zh-CN.md#forkcreate) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="listcheckpoints"></a>**listCheckpoints**<br>`GET /api/v1/sessions/{session_id}/checkpoints` | — | 200 [CheckpointPage](api-models.zh-CN.md#checkpointpage) |
| <a id="getcheckpointdetails"></a>**getCheckpointDetails**<br>`GET /api/v1/sessions/{session_id}/checkpoints/{checkpoint_id}` | — | 200 [CheckpointDetails](api-models.zh-CN.md#checkpointdetails) |

<a id="group-skills"></a>

## 技能 · 7

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listskills"></a>**listSkills**<br>`GET /api/v1/skills` | — | 200 [SkillPage](api-models.zh-CN.md#skillpage) |
| <a id="createskill"></a>**createSkill**<br>`POST /api/v1/skills` | [SkillCreate](api-models.zh-CN.md#skillcreate) | 201 [Skill](api-models.zh-CN.md#skill) |
| <a id="getskill"></a>**getSkill**<br>`GET /api/v1/skills/{skill_id}` | — | 200 [Skill](api-models.zh-CN.md#skill) |
| <a id="patchskill"></a>**patchSkill**<br>`PATCH /api/v1/skills/{skill_id}` | [SkillPatch](api-models.zh-CN.md#skillpatch) | 200 [Skill](api-models.zh-CN.md#skill) |
| <a id="deleteskill"></a>**deleteSkill**<br>`DELETE /api/v1/skills/{skill_id}` | — | 204 无正文 |
| <a id="validateskill"></a>**validateSkill**<br>`POST /api/v1/skills/validations` | [SkillValidation](api-models.zh-CN.md#skillvalidation) | 200 [ValidationResult](api-models.zh-CN.md#validationresult) |
| <a id="planskillimport"></a>**planSkillImport**<br>`POST /api/v1/skills/import-plans` | [ImportPlanCreate](api-models.zh-CN.md#importplancreate) | 201 [InstallationPlan](api-models.zh-CN.md#installationplan) |

<a id="group-workflows"></a>

## 工作流 · 11

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="listworkflows"></a>**listWorkflows**<br>`GET /api/v1/workflows` | — | 200 [WorkflowPage](api-models.zh-CN.md#workflowpage) |
| <a id="createworkflow"></a>**createWorkflow**<br>`POST /api/v1/workflows` | [WorkflowCreate](api-models.zh-CN.md#workflowcreate) | 201 [Workflow](api-models.zh-CN.md#workflow) |
| <a id="getworkflow"></a>**getWorkflow**<br>`GET /api/v1/workflows/{workflow_id}` | — | 200 [Workflow](api-models.zh-CN.md#workflow) |
| <a id="patchworkflow"></a>**patchWorkflow**<br>`PATCH /api/v1/workflows/{workflow_id}` | [WorkflowPatch](api-models.zh-CN.md#workflowpatch) | 200 [Workflow](api-models.zh-CN.md#workflow) |
| <a id="deleteworkflow"></a>**deleteWorkflow**<br>`DELETE /api/v1/workflows/{workflow_id}` | — | 204 无正文 |
| <a id="listworkflowversions"></a>**listWorkflowVersions**<br>`GET /api/v1/workflows/{workflow_id}/versions` | — | 200 [WorkflowVersionPage](api-models.zh-CN.md#workflowversionpage) |
| <a id="createworkflowversion"></a>**createWorkflowVersion**<br>`POST /api/v1/workflows/{workflow_id}/versions` | [WorkflowVersionCreate](api-models.zh-CN.md#workflowversioncreate) | 201 [WorkflowVersion](api-models.zh-CN.md#workflowversion) |
| <a id="getworkflowversion"></a>**getWorkflowVersion**<br>`GET /api/v1/workflows/{workflow_id}/versions/{version_id}` | — | 200 [WorkflowVersion](api-models.zh-CN.md#workflowversion) |
| <a id="validateworkflow"></a>**validateWorkflow**<br>`POST /api/v1/workflow-validations` | [WorkflowValidation](api-models.zh-CN.md#workflowvalidation) | 200 [ValidationResult](api-models.zh-CN.md#validationresult) |
| <a id="convertworkflow"></a>**convertWorkflow**<br>`POST /api/v1/workflow-conversions` | [WorkflowConversion](api-models.zh-CN.md#workflowconversion) | 200 [WorkflowConversionResult](api-models.zh-CN.md#workflowconversionresult)<br>202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="runworkflow"></a>**runWorkflow**<br>`POST /api/v1/workflows/{workflow_id}/runs` | [WorkflowRunCreate](api-models.zh-CN.md#workflowruncreate) | 202 [RunAccepted](api-models.zh-CN.md#runaccepted) |

<a id="group-workspaces"></a>

## 工作区 · 11

| 操作与路径 | 请求体 | 成功响应 |
|---|---|---|
| <a id="getworkspaceavailability"></a>**getWorkspaceAvailability**<br>`GET /api/v1/workspaces/{workspace_id}/availability` | — | 200 [WorkspaceAvailability](api-models.zh-CN.md#workspaceavailability) |
| <a id="reassociateworkspace"></a>**reassociateWorkspace**<br>`POST /api/v1/workspaces/{workspace_id}/reassociate` | [WorkspaceReassociate](api-models.zh-CN.md#workspacereassociate) | 200 [Workspace](api-models.zh-CN.md#workspace) |
| <a id="listworkspaces"></a>**listWorkspaces**<br>`GET /api/v1/workspaces` | — | 200 [WorkspacePage](api-models.zh-CN.md#workspacepage) |
| <a id="createworkspace"></a>**createWorkspace**<br>`POST /api/v1/workspaces` | [WorkspaceCreate](api-models.zh-CN.md#workspacecreate) | 201 [Workspace](api-models.zh-CN.md#workspace) |
| <a id="getworkspace"></a>**getWorkspace**<br>`GET /api/v1/workspaces/{workspace_id}` | — | 200 [Workspace](api-models.zh-CN.md#workspace) |
| <a id="patchworkspace"></a>**patchWorkspace**<br>`PATCH /api/v1/workspaces/{workspace_id}` | [WorkspacePatch](api-models.zh-CN.md#workspacepatch) | 200 [Workspace](api-models.zh-CN.md#workspace) |
| <a id="deleteworkspace"></a>**deleteWorkspace**<br>`DELETE /api/v1/workspaces/{workspace_id}` | — | 204 无正文 |
| <a id="getworkspaceconfiguration"></a>**getWorkspaceConfiguration**<br>`GET /api/v1/workspaces/{workspace_id}/configuration` | — | 200 [EffectiveConfiguration](api-models.zh-CN.md#effectiveconfiguration) |
| <a id="patchworkspaceconfiguration"></a>**patchWorkspaceConfiguration**<br>`PATCH /api/v1/workspaces/{workspace_id}/configuration` | [WorkspaceConfigurationPatch](api-models.zh-CN.md#workspaceconfigurationpatch) | 200 [EffectiveConfiguration](api-models.zh-CN.md#effectiveconfiguration) |
| <a id="importworkspace"></a>**importWorkspace**<br>`POST /api/v1/workspaces/{workspace_id}/imports` | [WorkspaceImport](api-models.zh-CN.md#workspaceimport) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
| <a id="exportworkspace"></a>**exportWorkspace**<br>`POST /api/v1/workspaces/{workspace_id}/exports` | [WorkspaceExport](api-models.zh-CN.md#workspaceexport) | 202 [JobAccepted](api-models.zh-CN.md#jobaccepted) |
