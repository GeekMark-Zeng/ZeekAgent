---
status: expired
reviewed: 2026-10-13
---

# CoreService API 数据模型

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

> Historical annotated reference. Some fields and counts are obsolete or incomplete. The generated current reference is [API models](../../../reference/api/api-models.md); the machine contract is authoritative.

rc.79：新增 AgentTask、AgentTaskContract、AgentTaskSummary、AgentTaskPage、AgentTaskMessage、AgentTaskMessageCreate、AgentTaskMessagePage、AgentTaskCancel；Run 和状态事件增加 awaiting_children。字段、分页、送达及取消语义见[异步任务监督](../../../reference/api/async-agent-tasks.md)。rc.78 的[任务和安全模式切换](../../reference/api/build-modes.md)继续有效。

当前契约仅支持直接工作区：WorkingCopy.storage_mode 固定为 workspace，root_path 为注册工作区目录。分叉继承历史并共享当前文件；变更集用于快照比较，不提供应用、决策或放弃入口。

[返回文档总索引](../../legacy-documentation-home.md)

本文列出 OpenAPI 中所有请求、响应和事件模型。字段名及规范说明保留英文，便于与机器规范逐项对照。关联行为与调用流程见 [API 参考](../../reference/api/api-reference.md)，事件传输见 [SSE 参考](../../../reference/api/api-events.md)。联合类型的分支互斥性与 if/then 条件以 OpenAPI 为准；单张字段表不能替代这些约束。

| Model | Group |
|---|---|
| [CloudIdentityOptions](#cloudidentityoptions) | configuration |
| [SpendGuardOptions](#spendguardoptions) | configuration |
| [KalibrOptions](#kalibroptions) | configuration |
| [OCIOptions](#ocioptions) | configuration |
| [WatsonxOptions](#watsonxoptions) | configuration |
| [BedrockOptions](#bedrockoptions) | configuration |
| [VertexOptions](#vertexoptions) | configuration |
| [AbsoOptions](#absooptions) | configuration |
| [RunInputPage](#runinputpage) | configuration |
| [RunQuestionPage](#runquestionpage) | configuration |
| [RunQuestion](#runquestion) | configuration |
| [CloudflareOptions](#cloudflareoptions) | configuration |
| [WorkflowNodeEventPayload](#workflownodeeventpayload) | events |
| [WorkflowNodeEvent](#workflownodeevent) | events |
| [ChangeSetJobResult](#changesetjobresult) | changes |
| [FileState](#filestate) | changes |
| [WorkingCopySettings](#workingcopysettings) | runtime |
| [WorkingCopyJobResult](#workingcopyjobresult) | jobs |
| [Id](#id) | common |
| [Cursor](#cursor) | common |
| [Digest](#digest) | common |
| [JsonValue](#jsonvalue) | common |
| [JsonObject](#jsonobject) | common |
| [JsonSchemaDocument](#jsonschemadocument) | common |
| [Scope](#scope) | common |
| [Permission](#permission) | common |
| [ExecutionMode](#executionmode) | common |
| [ResourceSource](#resourcesource) | common |
| [WriteScope](#writescope) | common |
| [Diagnostic](#diagnostic) | common |
| [ErrorCode](#errorcode) | common |
| [ErrorResponse](#errorresponse) | common |
| [JobAccepted](#jobaccepted) | common |
| [RunAccepted](#runaccepted) | common |
| [ArtifactRef](#artifactref) | common |
| [ValidationResult](#validationresult) | common |
| [CheckpointRef](#checkpointref) | common |
| [InputTextBlock](#inputtextblock) | common |
| [InputImageBlock](#inputimageblock) | common |
| [InputBlock](#inputblock) | common |
| [UserInput](#userinput) | common |
| [ContentBlock](#contentblock) | common |
| [FormatSelection](#formatselection) | common |
| [ExportOptions](#exportoptions) | common |
| [SourceReference](#sourcereference) | common |
| [ExecutionContext](#executioncontext) | common |
| [Usage](#usage) | common |
| [RunStatus](#runstatus) | runtime |
| [JobStatus](#jobstatus) | runtime |
| [Limits](#limits) | runtime |
| [SearchSettings](#searchsettings) | runtime |
| [MemorySettings](#memorysettings) | runtime |
| [ToolPermissionSettings](#toolpermissionsettings) | runtime |
| [ServiceSettings](#servicesettings) | runtime |
| [SettingsPatch](#settingspatch) | runtime |
| [Health](#health) | runtime |
| [Capabilities](#capabilities) | runtime |
| [Workspace](#workspace) | runtime |
| [WorkspaceAvailability](#workspaceavailability) | runtime |
| [WorkspaceReassociate](#workspacereassociate) | runtime |
| [WorkspaceCreate](#workspacecreate) | runtime |
| [WorkspacePatch](#workspacepatch) | runtime |
| [EffectiveConfiguration](#effectiveconfiguration) | runtime |
| [WorkspaceConfigurationPatch](#workspaceconfigurationpatch) | runtime |
| [WorkspaceImport](#workspaceimport) | runtime |
| [WorkspaceExport](#workspaceexport) | runtime |
| [Session](#session) | runtime |
| [SessionFromMessage](#sessionfrommessage) | runtime |
| [SessionStarted](#sessionstarted) | runtime |
| [SessionTitleJobResult](#sessiontitlejobresult) | jobs |
| [SessionDeleteJobResult](#sessiondeletejobresult) | jobs |
| [SessionPatch](#sessionpatch) | runtime |
| [SessionTree](#sessiontree) | runtime |
| [Message](#message) | runtime |
| [MessageHit](#messagehit) | runtime |
| [Turn](#turn) | runtime |
| [TurnCreate](#turncreate) | runtime |
| [TurnRetry](#turnretry) | runtime |
| [Run](#run) | runtime |
| [Invocation](#invocation) | runtime |
| [Attempt](#attempt) | runtime |
| [RunInput](#runinput) | runtime |
| [RunInputCreate](#runinputcreate) | runtime |
| [RunCancel](#runcancel) | runtime |
| [ResumePreviewCreate](#resumepreviewcreate) | runtime |
| [ResumePreview](#resumepreview) | runtime |
| [RunResume](#runresume) | runtime |
| [Checkpoint](#checkpoint) | runtime |
| [ForkPreviewCreate](#forkpreviewcreate) | runtime |
| [ForkPreview](#forkpreview) | runtime |
| [ForkCreate](#forkcreate) | runtime |
| [Job](#job) | runtime |
| [Artifact](#artifact) | runtime |
| [ArtifactUpload](#artifactupload) | runtime |
| [SharePreview](#sharepreview) | runtime |
| [SharePreviewCreate](#sharepreviewcreate) | runtime |
| [ShareCreate](#sharecreate) | runtime |
| [RunSnapshot](#runsnapshot) | runtime |
| [WorkspacePage](#workspacepage) | runtime |
| [SessionPage](#sessionpage) | runtime |
| [MessagePage](#messagepage) | runtime |
| [MessageHitPage](#messagehitpage) | runtime |
| [TurnPage](#turnpage) | runtime |
| [RunPage](#runpage) | runtime |
| [AttemptPage](#attemptpage) | runtime |
| [InvocationPage](#invocationpage) | runtime |
| [CheckpointPage](#checkpointpage) | runtime |
| [ArtifactPage](#artifactpage) | runtime |
| [JobPage](#jobpage) | runtime |
| [Operation](#operation) | execution |
| [OperationResolution](#operationresolution) | execution |
| [Approval](#approval) | execution |
| [ApprovalDecision](#approvaldecision) | execution |
| [ApprovalDecisionResult](#approvaldecisionresult) | execution |
| [Grant](#grant) | execution |
| [Process](#process) | execution |
| [ProcessStop](#processstop) | execution |
| [WorkingCopy](#workingcopy) | execution |
| [ChangeFile](#changefile) | execution |
| [ChangeSet](#changeset) | execution |
| [ChangeSetCreate](#changesetcreate) | execution |
| [GitOperationCreate](#gitoperationcreate) | execution |
| [OperationPage](#operationpage) | execution |
| [ApprovalPage](#approvalpage) | execution |
| [GrantPage](#grantpage) | execution |
| [ProcessPage](#processpage) | execution |
| [ChangeSetPage](#changesetpage) | execution |
| [ChangeFilePage](#changefilepage) | execution |
| [AgentDefinition](#agentdefinition) | configuration |
| [Agent](#agent) | configuration |
| [AgentCreate](#agentcreate) | configuration |
| [AgentPatch](#agentpatch) | configuration |
| [ModelProfile](#modelprofile) | configuration |
| [DiscoveredModel](#discoveredmodel) | configuration |
| [EmbeddingProfile](#embeddingprofile) | configuration |
| [ProviderIntegration](#providerintegration) | configuration |
| [ProviderIntegrationCatalog](#providerintegrationcatalog) | configuration |
| [AzureOpenAIOptions](#azureopenaioptions) | configuration |
| [ShroudOptions](#shroudoptions) | configuration |
| [ProviderDefinition](#providerdefinition) | configuration |
| [Provider](#provider) | configuration |
| [ProviderCreate](#providercreate) | configuration |
| [ProviderPatch](#providerpatch) | configuration |
| [ProviderTest](#providertest) | configuration |
| [OAuthTokenValue](#oauthtokenvalue) | configuration |
| [CredentialKind](#credentialkind) | configuration |
| [KeyringCredentialCreate](#keyringcredentialcreate) | configuration |
| [EnvironmentCredentialCreate](#environmentcredentialcreate) | configuration |
| [CredentialCreate](#credentialcreate) | configuration |
| [Credential](#credential) | configuration |
| [SkillDefinition](#skilldefinition) | configuration |
| [Skill](#skill) | configuration |
| [SkillCreate](#skillcreate) | configuration |
| [SkillPatch](#skillpatch) | configuration |
| [SkillValidation](#skillvalidation) | configuration |
| [ImportPlanCreate](#importplancreate) | configuration |
| [InstallationPlan](#installationplan) | configuration |
| [InstallationExecute](#installationexecute) | configuration |
| [Plugin](#plugin) | configuration |
| [PluginPatch](#pluginpatch) | configuration |
| [McpAuthConfig](#mcpauthconfig) | configuration |
| [StdioConnectionConfig](#stdioconnectionconfig) | configuration |
| [NetworkTarget](#networktarget) | configuration |
| [HttpConnectionConfig](#httpconnectionconfig) | configuration |
| [McpConnectionConfig](#mcpconnectionconfig) | configuration |
| [McpServer](#mcpserver) | configuration |
| [McpServerCreate](#mcpservercreate) | configuration |
| [McpServerPatch](#mcpserverpatch) | configuration |
| [McpConnection](#mcpconnection) | configuration |
| [McpConnectionCreate](#mcpconnectioncreate) | configuration |
| [McpTool](#mcptool) | configuration |
| [McpToolPatch](#mcptoolpatch) | configuration |
| [AuthorizationCreate](#authorizationcreate) | configuration |
| [Authorization](#authorization) | configuration |
| [OAuthCallbackResult](#oauthcallbackresult) | configuration |
| [Memory](#memory) | configuration |
| [MemoryCreate](#memorycreate) | configuration |
| [MemoryPatch](#memorypatch) | configuration |
| [MemorySearch](#memorysearch) | configuration |
| [MemorySearchResult](#memorysearchresult) | configuration |
| [ContextSource](#contextsource) | context |
| [ContextSettings](#contextsettings) | context |
| [Context](#context) | configuration |
| [CompressionPreview](#compressionpreview) | configuration |
| [ContextCompression](#contextcompression) | configuration |
| [CompressionResult](#compressionresult) | configuration |
| [ContextClear](#contextclear) | configuration |
| [ContextClearResult](#contextclearresult) | configuration |
| [Command](#command) | configuration |
| [CommandExecute](#commandexecute) | configuration |
| [CommandResult](#commandresult) | configuration |
| [CatalogItem](#catalogitem) | configuration |
| [AgentPage](#agentpage) | configuration |
| [ProviderPage](#providerpage) | configuration |
| [ModelPage](#modelpage) | configuration |
| [SkillPage](#skillpage) | configuration |
| [PluginPage](#pluginpage) | configuration |
| [McpServerPage](#mcpserverpage) | configuration |
| [McpConnectionPage](#mcpconnectionpage) | configuration |
| [McpToolPage](#mcptoolpage) | configuration |
| [MemoryPage](#memorypage) | configuration |
| [CommandPage](#commandpage) | configuration |
| [CatalogPage](#catalogpage) | configuration |
| [Binding](#binding) | workflows |
| [ErrorPolicy](#errorpolicy) | workflows |
| [AgentNode](#agentnode) | workflows |
| [BranchNode](#branchnode) | workflows |
| [ApprovalNode](#approvalnode) | workflows |
| [McpToolNode](#mcptoolnode) | workflows |
| [SubgraphNode](#subgraphnode) | workflows |
| [WorkflowNode](#workflownode) | workflows |
| [Edge](#edge) | workflows |
| [Loop](#loop) | workflows |
| [Reducer](#reducer) | workflows |
| [WorkflowDocument](#workflowdocument) | workflows |
| [Workflow](#workflow) | workflows |
| [WorkflowVersion](#workflowversion) | workflows |
| [WorkflowCreate](#workflowcreate) | workflows |
| [WorkflowPatch](#workflowpatch) | workflows |
| [WorkflowSource](#workflowsource) | workflows |
| [WorkflowVersionCreate](#workflowversioncreate) | workflows |
| [WorkflowValidation](#workflowvalidation) | workflows |
| [WorkflowConversion](#workflowconversion) | workflows |
| [WorkflowConversionResult](#workflowconversionresult) | workflows |
| [WorkflowRunCreate](#workflowruncreate) | workflows |
| [Breakpoint](#breakpoint) | workflows |
| [BreakpointSet](#breakpointset) | workflows |
| [BreakpointsUpdate](#breakpointsupdate) | workflows |
| [DebugState](#debugstate) | workflows |
| [DebugStep](#debugstep) | workflows |
| [DebugUpdate](#debugupdate) | workflows |
| [WorkflowPage](#workflowpage) | workflows |
| [WorkflowVersionPage](#workflowversionpage) | workflows |
| [RunEventPayload](#runeventpayload) | events |
| [RunEvent](#runevent) | events |
| [AttemptEventPayload](#attempteventpayload) | events |
| [AttemptEvent](#attemptevent) | events |
| [MessageDeltaEventPayload](#messagedeltaeventpayload) | events |
| [MessageDeltaEvent](#messagedeltaevent) | events |
| [MessageCompletedEventPayload](#messagecompletedeventpayload) | events |
| [MessageCompletedEvent](#messagecompletedevent) | events |
| [MessageFailedEventPayload](#messagefailedeventpayload) | events |
| [MessageFailedEvent](#messagefailedevent) | events |
| [ToolCallDeltaEventPayload](#toolcalldeltaeventpayload) | events |
| [ToolCallDeltaEvent](#toolcalldeltaevent) | events |
| [ToolExecutionEventPayload](#toolexecutioneventpayload) | events |
| [ToolExecutionEvent](#toolexecutionevent) | events |
| [SubagentEventPayload](#subagenteventpayload) | events |
| [SubagentEvent](#subagentevent) | events |
| [PhaseEventPayload](#phaseeventpayload) | events |
| [PhaseEvent](#phaseevent) | events |
| [ApprovalEventPayload](#approvaleventpayload) | events |
| [ApprovalEvent](#approvalevent) | events |
| [InputRequestEventPayload](#inputrequesteventpayload) | events |
| [InputRequestEvent](#inputrequestevent) | events |
| [InputProgressEventPayload](#inputprogresseventpayload) | events |
| [InputProgressEvent](#inputprogressevent) | events |
| [CheckpointEventPayload](#checkpointeventpayload) | events |
| [CheckpointEvent](#checkpointevent) | events |
| [RecoveryEventPayload](#recoveryeventpayload) | events |
| [RecoveryEvent](#recoveryevent) | events |
| [UsageEventPayload](#usageeventpayload) | events |
| [UsageEvent](#usageevent) | events |
| [ContextEventPayload](#contexteventpayload) | events |
| [ContextEvent](#contextevent) | events |
| [MemoryEventPayload](#memoryeventpayload) | events |
| [MemoryEvent](#memoryevent) | events |
| [ChangeSetEventPayload](#changeseteventpayload) | events |
| [ChangeSetEvent](#changesetevent) | events |
| [ArtifactEventPayload](#artifacteventpayload) | events |
| [ArtifactEvent](#artifactevent) | events |
| [JobEventPayload](#jobeventpayload) | events |
| [JobEvent](#jobevent) | events |
| [ProcessStatusEventPayload](#processstatuseventpayload) | events |
| [ProcessStatusEvent](#processstatusevent) | events |
| [ProcessOutputEventPayload](#processoutputeventpayload) | events |
| [ProcessOutputEvent](#processoutputevent) | events |
| [McpStatusEventPayload](#mcpstatuseventpayload) | events |
| [McpStatusEvent](#mcpstatusevent) | events |
| [ConfigurationEventPayload](#configurationeventpayload) | events |
| [ConfigurationEvent](#configurationevent) | events |
| [ServerEvent](#serverevent) | events |
| [ModelDiscover](#modeldiscover) | configuration |
| [PhaseSummary](#phasesummary) | runtime |
| [PipelineSettings](#pipelinesettings) | pipeline |
| [IntentDecision](#intentdecision) | pipeline |
| [VerificationSettings](#verificationsettings) | pipeline |
| [VerificationCheck](#verificationcheck) | pipeline |
| [VerificationReport](#verificationreport) | pipeline |
| [ForkSettings](#forksettings) | forks |
| [FileBoundary](#fileboundary) | forks |
| [WorkspaceImportJobResult](#workspaceimportjobresult) | jobs |
| [WorkspaceExportJobResult](#workspaceexportjobresult) | jobs |
| [ForkJobResult](#forkjobresult) | jobs |
| [ExportJobResult](#exportjobresult) | jobs |
| [ShareJobResult](#sharejobresult) | jobs |
| [InstallationJobResult](#installationjobresult) | jobs |
| [GitJobResult](#gitjobresult) | jobs |
| [MemoryExtractionJobResult](#memoryextractionjobresult) | jobs |
| [McpConnectionJobResult](#mcpconnectionjobresult) | jobs |
| [IndexRebuildJobResult](#indexrebuildjobresult) | jobs |
| [IndexRebuild](#indexrebuild) | jobs |
| [IndexRebuildCancel](#indexrebuildcancel) | jobs |
| [ProviderTestJobResult](#providertestjobresult) | jobs |
| [ModelDiscoveryJobResult](#modeldiscoveryjobresult) | jobs |
| [WorkflowConversionJobResult](#workflowconversionjobresult) | jobs |
| [JobResult](#jobresult) | jobs |
| [JobResume](#jobresume) | jobs |
| [ExportSettings](#exportsettings) | configuration |

### `Id`

Opaque identifier. Clients must not derive filesystem paths from it.

string

### `Cursor`

Opaque cursor bound to the event epoch or pagination snapshot and query.

string

### `Digest`

SHA-256 of canonical content.

string

```json
"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
```

### `JsonValue`

Application-defined finite JSON value. Unknown tool fields are allowed only inside explicitly dynamic values.

JSON

### `JsonObject`

Application-defined JSON object; not an escape from the enclosing request schema.

object

**动态字段值类型**: [JsonValue](api-models-annotated.md#jsonvalue)

### `JsonSchemaDocument`

Restricted JSON Schema 2020-12. Only local $ref is permitted; the service validates the allowed vocabulary.

object

**动态字段值类型**: [JsonValue](api-models-annotated.md#jsonvalue)

```json
{"type":"object","additionalProperties":false}
```

### `Scope`

`user / workspace / session`

### `Permission`

`workspace_readonly / workspace_full / full`

### `ExecutionMode`

`trusted_local / isolated`

### `ResourceSource`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `scope` | `builtin / user_common / user_zeek / workspace_common / workspace_zeek / plugin` | 是 | - |  |
| `scope_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `path` | string / null | 否 | - |  |
| `qualified_name` | string | 是 | - |  |
| `writable` | boolean | 是 | - |  |
| `digest` | [Digest](api-models-annotated.md#digest) / null | 否 | - |  |

允许额外字段

### `WriteScope`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `scope` | `user / workspace` | 是 | - |  |
| `workspace_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"scope":{"const":"workspace"}},"required":["scope"]},"then":{"required":["workspace_id"],"properties":{"workspace_id":{"$ref":"#/components/schemas/Id"}}}}]}
```

### `Diagnostic`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `code` | string | 是 | - |  |
| `message` | string | 是 | - |  |
| `path` | string / null | 否 | - |  |
| `severity` | `error / warning / info` | 是 | - |  |
| `details` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |

允许额外字段

### `ErrorCode`

`invalid_request / invalid_workflow / invalid_tool_group / node_type_not_supported / local_access_required / permission_denied / origin_rejected / host_rejected / resource_not_found / session_busy / approval_resolved / run_generation_conflict / merge_conflict / idempotency_conflict / event_cursor_expired / snapshot_expired / checkpoint_expired / preview_expired / version_conflict / version_required / capacity_exceeded / dependency_unavailable / system_keyring_unavailable / env_missing / model_capability_unsupported / credential_unavailable / unsupported_media_type / payload_too_large / range_not_satisfiable / operation_result_unknown / dependency_conflict / internal_error`

### `ErrorResponse`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `error` | object | 是 | - |  |

允许额外字段

**`ErrorResponse.error`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `code` | [ErrorCode](api-models-annotated.md#errorcode) | 是 | - |  |
| `message` | string | 是 | - |  |
| `retryable` | boolean | 是 | - |  |
| `request_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `details` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |

### `JobAccepted`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `job_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `status` | `queued / running / waiting_approval` | 是 | - |  |
| `operation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `links` | object | 是 | - |  |

允许额外字段

### `RunAccepted`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `turn_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `status` | [RunStatus](api-models-annotated.md#runstatus) | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `links` | object | 是 | - |  |

允许额外字段

### `ArtifactRef`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `digest` | [Digest](api-models-annotated.md#digest) / null | 否 | - |  |
| `media_type` | string | 否 | - |  |
| `byte_length` | integer | 否 | - |  minimum=0 |

允许额外字段

### `ValidationResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `valid` | boolean | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |
| `compiled_graph_digest` | [Digest](api-models-annotated.md#digest) / null | 否 | - |  |
| `capabilities` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |

允许额外字段

### `CheckpointRef`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `thread_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `checkpoint_ns` | string | 是 | - |  |
| `checkpoint_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `graph_version` | string | 是 | - |  |
| `config_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |

拒绝未声明字段

### `InputTextBlock`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"text"` | 是 | - |  |
| `text` | string | 是 | - |  minLength=1 |

拒绝未声明字段

### `InputImageBlock`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"image"` | 是 | - |  |
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `detail` | `auto / low / high` | 否 | "auto" |  |

拒绝未声明字段

### `InputBlock`

**联合类型分支**: oneOf([InputTextBlock](api-models-annotated.md#inputtextblock), [InputImageBlock](api-models-annotated.md#inputimageblock))

### `UserInput`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `content_blocks` | array<[InputBlock](api-models-annotated.md#inputblock)> | 是 | - |  minItems=1 |
| `attachments` | array<[Id](api-models-annotated.md#id)> | 否 | [] |  |
| `mentioned_agents` | array<string> | 否 | [] | 轮次和 steer 输入中的强制子 Agent 引用；支持资源 ID、完整来源名和无歧义裸名。answer 不用于请求新 Agent。 |
| `selected_skill_ids` | array<string> | 否 | [] | 显式选择的技能资源 ID，必须唯一；首轮、后续轮次和 steer 均支持，在主 Agent 处理该输入前加载。answer 不接受技能选择。 |

拒绝未声明字段

### `ContentBlock`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `text / image / reasoning / tool_call / tool_result / artifact` | 是 | - |  |
| `block_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `text` | string / null | 否 | - |  |
| `artifact_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `tool_call_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `tool_name` | string / null | 否 | - |  |
| `data` | [JsonValue](api-models-annotated.md#jsonvalue) | 否 | - |  |

允许额外字段

### `FormatSelection`

`html / markdown / json`

### `ExportOptions`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `format` | [FormatSelection](api-models-annotated.md#formatselection) | 是 | - |  |
| `include_subagent_details` | boolean | 否 | false |  |
| `include_artifacts` | boolean | 否 | false |  |
| `include_images` | boolean | 否 | false |  |

拒绝未声明字段

### `SourceReference`

**联合类型分支**: oneOf(object, object, object)

**`SourceReference oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"local"` | 是 | - |  |
| `path` | string | 是 | - |  minLength=1 |

**`SourceReference oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"git"` | 是 | - |  |
| `url` | string (uri) | 是 | - |  |
| `ref` | string / null | 否 | - |  |

**`SourceReference oneOf[3]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"artifact"` | 是 | - |  |
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |

### `ExecutionContext`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `mode` | [ExecutionMode](api-models-annotated.md#executionmode) | 是 | - |  |
| `environment_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `working_copy_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `trusted_host_mcp` | boolean | 否 | false |  |

允许额外字段

### `Usage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `input_tokens` | integer / null | 否 | - |  |
| `output_tokens` | integer / null | 否 | - |  |
| `total_tokens` | integer / null | 否 | - |  |
| `cost_amount` | number / null | 否 | - |  |
| `currency` | string / null | 否 | - |  |
| `estimated` | boolean | 是 | - |  |
| `source` | `provider / local_estimate / unavailable` | 是 | - |  |

允许额外字段

### `RunStatus`

`queued / running / waiting_approval / waiting_input / paused / cancelling / cancelled / failed / succeeded / recovery_required`

### `JobStatus`

`queued / running / waiting_approval / succeeded / failed / cancelled / recovery_required`

### `Limits`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `subagents_per_run` | integer | 否 | 5 |  minimum=1 |
| `concurrent_model_requests` | integer | 否 | 10 |  minimum=1 |
| `tool_timeout_seconds` | integer | 否 | 120 |  minimum=1 |
| `run_active_seconds` | integer | 否 | 3600 |  minimum=1 |
| `event_retention_days` | integer | 否 | 7 |  minimum=1 |
| `checkpoints_per_thread` | integer | 否 | 100 |  minimum=1 |
| `database_backups` | integer | 否 | 5 |  minimum=1 |

拒绝未声明字段

### `SearchSettings`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `provider` | `tavily / brave` | 否 | "tavily" |  |
| `credential_ref` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `enabled` | boolean | 否 | true |  |

拒绝未声明字段

### `MemorySettings`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `automatic_extraction` | boolean | 否 | false |  |
| `extraction_model_ref` | string / null | 否 | - |  |
| `retrieval_enabled` | boolean | 否 | true | 自动相关检索，与提取独立 |
| `max_injected_tokens` | integer | 否 | 2048 | 完整记忆块的 token 估算预算，minimum=1 |
| `top_k` | integer | 否 | 5 |  minimum=1 |

拒绝未声明字段

### `ServiceSettings`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `limits` | [Limits](api-models-annotated.md#limits) | 是 | - |  |
| `search` | [SearchSettings](api-models-annotated.md#searchsettings) | 是 | - |  |
| `exports` | [ExportSettings](#exportsettings) | 否 | - | 导出与 Gist 服务额度 |
| `working_copies` | [WorkingCopySettings](#workingcopysettings) | 否 | - | D63–D68 工作副本采集设置 |
| `installations` | [InstallationSettings](#installationsettings) | 否 | - | 用户级安装额度，重启后生效 |
| `pipeline` | [PipelineSettings](#pipelinesettings) | 否 | - | 意图与规划阶段配置 |
| `memory` | [MemorySettings](api-models-annotated.md#memorysettings) | 是 | - |  |
| `default_model_ref` | string / null | 否 | null | D39 服务默认主模型；排在本轮、会话、主 Agent、工作区选择之后；字符串不能为空 |
| `allowed_origins` | array<string (uri)> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 否 | - |  |

允许额外字段

### `SettingsPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `limits` | [Limits](api-models-annotated.md#limits) | 否 | - |  |
| `installations` | [InstallationSettings](#installationsettings) | 否 | - | 安装额度的部分更新 |
| `pipeline` | [PipelineSettings](#pipelinesettings) | 否 | - | 对用户/工作区配置的阶段设置进行覆盖 |
| `search` | [SearchSettings](api-models-annotated.md#searchsettings) | 否 | - |  |
| `exports` | [ExportSettings](#exportsettings) | 否 | - | 导出与 Gist 服务额度 |
| `working_copies` | [WorkingCopySettings](#workingcopysettings) | 否 | - | D63–D68 工作副本采集设置 |
| `memory` | [MemorySettings](api-models-annotated.md#memorysettings) | 否 | - |  |
| `default_model_ref` | string / null | 否 | - | 省略保持，null 清除服务默认值；影响后续 Turn |
| `allowed_origins` | array<string (uri)> | 否 | - |  |

拒绝未声明字段

```json
{"limits":{"tool_timeout_seconds":120}}
```

### `Health`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `status` | `ok / degraded / unavailable` | 是 | - |  |
| `service_version` | string | 是 | - |  |
| `storage` | `ready / unavailable` | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `Capabilities`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `api_version` | `"v1"` | 是 | - |  |
| `openapi_version` | `"3.1.0"` | 否 | - |  |
| `workflow_node_types` | array<`agent / branch / approval / mcp_tool / subgraph`> | 是 | - |  |
| `execution_backends` | array<[ExecutionMode](api-models-annotated.md#executionmode)> | 是 | - |  |
| `pty` | `false` | 是 | - |  |
| `client_authentication` | `"none"` | 是 | - |  |
| `limits` | [Limits](api-models-annotated.md#limits) | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 否 | - |  |
| `implemented_operations` | array<string> | 否 | - | 当前构建已实现的操作标识；具体执行后端仍需检查可用性。 |

允许额外字段

### `Workspace`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `root_path` | string | 是 | - |  |
| `name` | string | 是 | - |  |
| `vcs_kind` | `git / none` | 是 | - |  |
| `configuration_version` | integer | 是 | - |  minimum=1 |
| `execution_backends` | array<[ExecutionMode](api-models-annotated.md#executionmode)> | 否 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 否 | - |  |
| `archived` | boolean | 否 | false | 当前归档状态。 |
| `deleted_at` | date-time / null | 否 | null | 逻辑删除时间，仅维护列表可见。 |

拒绝未声明字段

### `WorkspaceCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `root_path` | string | 是 | - |  minLength=1 |
| `name` | string | 否 | - |  minLength=1 |

拒绝未声明字段

### `WorkspacePatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 否 | - |  minLength=1 |
| `archived` | boolean | 否 | - | true 归档，false 恢复。 |

至少提供一个字段；不接受 null。拒绝未声明字段

### `EffectiveConfiguration`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `version` | integer | 是 | - |  minimum=1 |
| `config_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `effective` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `source_layers` | array<[ResourceSource](api-models-annotated.md#resourcesource)> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `WorkspaceConfigurationPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `default_agent` | string | 否 | - |  |
| `model_ref` | string / null | 否 | - |  |
| `execution_mode` | [ExecutionMode](api-models-annotated.md#executionmode) | 否 | - |  |
| `memory` | [MemorySettings](api-models-annotated.md#memorysettings) | 否 | - |  |
| `search` | [SearchSettings](api-models-annotated.md#searchsettings) | 否 | - |  |

拒绝未声明字段

### `WorkspaceImport`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source_ref` | [SourceReference](api-models-annotated.md#sourcereference) | 是 | - |  |
| `selection` | array<`configuration / sessions / memories / workflows / skills / agents`> | 是 | - |  minItems=1 |
| `conflict_policy` | `reject / rename` | 否 | "reject" |  |

拒绝未声明字段

### `WorkspaceExport`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `selection` | array<`configuration / sessions / memories / workflows / skills / agents`> | 是 | - |  minItems=1 |

拒绝未声明字段

### `Session`

rc.75 新增可选 `reasoning_effort: string | null`，默认 null。非空值仅覆盖当前选中主模型的思考强度，在新轮次生效；格式、能力校验和冻结语义见[会话模型设置](../../../implementation/core-service/session-model-settings.md)。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `workspace_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `title` | string | 是 | - |  |
| `mode` | string | 是 | - | 当前会话的默认主 Agent；未配置默认值时新会话使用 deepbuild。 |
| `permission_level` | `workspace_readonly / workspace_full / full` | 否 | workspace_full | 会话执行权限 |
| `model_ref` | string / null | 否 | - |  |
| `execution_mode` | [ExecutionMode](api-models-annotated.md#executionmode) | 是 | - |  |
| `parent_session_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `working_copy_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `active_run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `archived` | boolean | 是 | - |  |
| `context_epoch` | integer | 是 | - |  minimum=0 |

允许额外字段

新增生命周期字段：`deleted_at`、`purged_at`（date-time/null），以及 `deletion_job_id`（string/null）；均默认 null。普通访问不返回已删除会话，维护列表 deleted=true 可读取这些字段。

### `SessionFromMessage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `workspace_id` | [Id](#id) / null | 是 | - | null 表示无工作区 |
| `execution_mode` | [ExecutionMode](#executionmode) | 是 | - | 原有执行隔离语义 |
| `input` | [UserInput](#userinput) | 是 | - | 必须有非空白文本、图片或附件 |
| `mode` | string / null | 否 | null | 省略/null 使用工作区或用户默认主 Agent；未配置时使用 deepbuild |
| `model_ref` | string / null | 否 | null | 指定会话模型；null 按 Agent、工作区、服务默认值解析 |
| `reasoning_effort` | string / null | 否 | null | 会话主模型思考强度；null 继承模型配置的默认值 |
| `permission_level` | `workspace_readonly / workspace_full / full` | 否 | workspace_full | 首轮及后续会话的权限选择 |

拒绝未声明字段，包括 `title`。旧 `SessionCreate` 已从公共 API 移除。

### `SessionStarted`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| session | [Session](#session) | 是 | 已保存会话，title 先为首条消息的临时摘要 |
| run | [RunAccepted](#runaccepted) | 是 | 首轮已接受，无需再次提交首条消息 |
| title_job_id | [Id](#id) / null | 否 | 标题任务 ID；通过该 Job 的 result.usage 读取标题用量 |

拒绝未声明字段。Location 与 ETag 属于 session，run/job 有独立版本。幂等重放不会刷新原响应中的临时标题。

### `SessionTitleJobResult`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| kind | `session_title` | 否 | 固定结果种类 |
| session_id | [Id](#id) | 是 | 目标会话 |
| title | string | 是 | 生成的标题；跳过生成时为用户标题 |
| applied | boolean | 否 | 默认 false；只有自动标题实际发布时为 true |
| usage | [Usage](#usage) | 否 | 独立标题调用用量，未知保持 null |

Job.kind / JobResult 联合类型加入 session_title；Job 失败时由 diagnostics 提供原因。手动改名会阻止自动覆盖，applied=false 不代表主任务失败。

### `SessionPatch`

rc.75 新增 `reasoning_effort: string | null`：省略保持原值，null 恢复模型默认。仍要求最新 If-Match；之后接受的 Run 冻结该设置，不回写活动或已排队 Run。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `title` | string | 否 | - |  |
| `mode` | string | 否 | - |  |
| `model_ref` | string / null | 否 | - |  |
| `archived` | boolean | 否 | - |  |
| `permission_level` | `workspace_readonly / workspace_full / full` | 否 | - | 立即用于后续工具派发，包括活动子 Agent |

拒绝未声明字段

### `SessionTree`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `root_session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sessions` | array<[Session](api-models-annotated.md#session)> | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `Message`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `role` | `user / assistant / tool / system` | 是 | - |  |
| `agent_name` | string / null | 否 | - |  |
| `content_blocks` | array<[ContentBlock](api-models-annotated.md#contentblock)> | 是 | - |  |
| `status` | `streaming / completed / failed / superseded` | 是 | - |  |
| `source_ids` | array<[Id](api-models-annotated.md#id)> | 否 | - |  |
| `content_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |

允许额外字段

### `MessageHit`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message` | [Message](api-models-annotated.md#message) | 是 | - |  |
| `snippet` | string | 是 | - |  |
| `score` | number / null | 否 | - |  |

允许额外字段

### `Turn`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `ordinal` | integer | 是 | - |  minimum=1 |
| `status` | `queued / active / completed / failed / cancelled` | 是 | - |  |
| `input` | [UserInput](api-models-annotated.md#userinput) | 是 | - |  |
| `effective_run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |

允许额外字段

### `TurnCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `input` | [UserInput](api-models-annotated.md#userinput) | 是 | - |  |
| `mode` | string | 否 | - |  |
| `model_ref` | string / null | 否 | - |  |
| `busy_action` | `reject / queue` | 否 | "queue" |  |

拒绝未声明字段

```json
{"input":{"content_blocks":[{"type":"text","text":"Review this module."}],"mentioned_agents":["code-reviewer"]},"mode":"plan","busy_action":"queue"}
```

### `TurnRetry`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `retry_of_run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `mode` | string | 否 | - |  |
| `model_ref` | string / null | 否 | - |  |

拒绝未声明字段

### `Run`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `status` | [RunStatus](api-models-annotated.md#runstatus) | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `thread_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `workflow_version_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `config_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `graph_version` | string | 是 | - |  |
| `elapsed_ms` | integer | 是 | - |  minimum=0 |
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) / null | 否 | - |  |
| `checkpoint_sync` | `unverified / confirmed / mismatch` | 是 | - |  |
| `pending_input_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `pending_approval_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 是 | - |  |
| `origin_run_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `retry_of_run_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `phases` | array<[PhaseSummary](api-models-annotated.md#phasesummary)> | 是 | - |  |

允许额外字段

### `Invocation`

`structured_result` 可为 JSON 对象或 null，保存专业子调用的原生结构化结果；验证调度最终采用的证据校验结果在 PhaseSummary.details.reports 中。两者均为公开输出，不包含模型未公开的内部推理。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `parent_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `kind` | `main_agent / subagent / workflow` | 是 | - |  |
| `agent_ref` | string / null | 否 | - |  |
| `depth` | integer | 是 | - |  minimum=0 |
| `generation` | integer | 是 | - |  minimum=1 |
| `status` | [RunStatus](api-models-annotated.md#runstatus) | 是 | - |  |
| `model_ref` | string / null | 否 | - |  |
| `summary` | string / null | 否 | - |  |
| `artifact_ids` | array<[Id](api-models-annotated.md#id)> | 否 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 是 | - |  |
| `debug_capabilities` | array<`events / context / state / node_breakpoints`> | 是 | - |  |

允许额外字段

### `Attempt`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `model_ref` | string / null | 否 | - | 本次实际派发的模型引用；非模型尝试或未取得模型信息时为 null |
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `parent_attempt_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `kind` | `graph / model / tool` | 是 | - |  |
| `attempt_number` | integer | 是 | - |  minimum=1 |
| `status` | `running / succeeded / failed / cancelled` | 是 | - |  |
| `error` | [Diagnostic](api-models-annotated.md#diagnostic) / null | 否 | - |  |

允许额外字段

### `RunInput`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `kind` | `steer / answer` | 是 | - |  |
| `status` | `pending / applied / rejected / superseded` | 是 | - |  |
| `expected_generation` | integer | 是 | - |  minimum=1 |
| `applied_generation` | integer / null | 是 | - |  |
| `input` | [UserInput](api-models-annotated.md#userinput) | 是 | - |  |
| `question_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

允许额外字段

### `RunInputCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `steer / answer` | 是 | - |  |
| `input` | [UserInput](api-models-annotated.md#userinput) | 是 | - |  |
| `expected_generation` | integer | 是 | - |  minimum=1 |
| `question_id` | [Id](api-models-annotated.md#id) | 否 | - |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"kind":{"const":"answer"}},"required":["kind"]},"then":{"required":["question_id"],"properties":{"input":{"properties":{"mentioned_agents":{"maxItems":0}}}}}}]}
```

### `RunCancel`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `expected_generation` | integer | 是 | - |  minimum=1 |
| `reason` | string | 否 | - |  |

拒绝未声明字段

### `ResumePreviewCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `expected_generation` | integer | 是 | - |  minimum=1 |

拒绝未声明字段

### `ResumePreview`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `preview_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `impact_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `side_effects` | array<[Operation](api-models-annotated.md#operation)> | 是 | - |  |
| `file_differences` | array<[ChangeFile](api-models-annotated.md#changefile)> | 是 | - |  |
| `expires_at` | string (date-time) | 是 | - |  |

允许额外字段

### `RunResume`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `expected_generation` | integer | 是 | - |  minimum=1 |
| `action` | `continue / replay` | 是 | - |  |
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `resume_values` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `preview_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `impact_digest` | [Digest](api-models-annotated.md#digest) | 否 | - |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"action":{"const":"replay"}},"required":["action"]},"then":{"required":["preview_id","impact_digest"]}}]}
```

### `Checkpoint`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `recoverable` | boolean | 是 | - |  |
| `reason` | string / null | 否 | - |  |
| `superstep` | integer | 是 | - |  minimum=0 |
| `protected_by` | array<[Id](api-models-annotated.md#id)> | 是 | - | 保护资源 ID，或 `retention:namespace_head` / `retention:subgraph_parent` / `retention:branch_point` 保留原因标记 |

允许额外字段

### `ForkPreviewCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `expected_message_version` | integer | 是 | - |  minimum=1 |

拒绝未声明字段

### `ForkPreview`

`available_snapshots` 返回只读 FileBoundary 元数据及 manifest 下载链接，用于查看历史文件状态，不用于选择分叉文件。`omitted_message_ids` 包含所有未进入有效模型输入的消息；`omitted_open_group_ids` 专门标识未闭合工具组。原始前缀仍完整继承。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `preview_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `history_prefix_hash` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `requested_message_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `projection_boundary` | [Id](api-models-annotated.md#id) / null | 是 | - | 有效投影的最后消息；空投影为 null |
| `omitted_open_group_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `file_snapshot_ref` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `available_snapshot_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |
| `expires_at` | string (date-time) | 是 | - |  |

允许额外字段

### `ForkCreate`

请求只选择已冻结的历史预览，不接受文件快照选择字段。接受时再次校验历史前缀摘要、预览有效期及源会话配置版本；新会话直接共享注册工作区的当前文件。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `preview_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `history_prefix_hash` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `title` | string | 否 | - |  |

拒绝未声明字段

### `Job`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `kind` | `workspace_import / workspace_export / fork / export / share / installation / git / memory_extraction / mcp_connection / index_rebuild / provider_test / model_discovery / workflow_conversion / working_copy / changeset / session_title / session_delete` | 是 | - | 任务种类 |
| `status` | [JobStatus](api-models-annotated.md#jobstatus) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `attempts` | integer | 是 | - |  minimum=0 |
| `result` | [JobResult](api-models-annotated.md#jobresult) / null | 是 | - |  |
| `artifact_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `approval_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"status":{"const":"succeeded"}},"required":["status"]},"then":{"properties":{"result":{"$ref":"#/components/schemas/JobResult"}}}},{"if":{"properties":{"kind":{"const":"workspace_import"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/WorkspaceImportJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"workspace_export"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/WorkspaceExportJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"fork"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/ForkJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"export"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/ExportJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"share"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/ShareJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"installation"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/InstallationJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"git"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/GitJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"memory_extraction"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/MemoryExtractionJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"index_rebuild"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/IndexRebuildJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"provider_test"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/ProviderTestJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"model_discovery"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/ModelDiscoveryJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"workflow_conversion"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/WorkflowConversionJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"working_copy"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/WorkingCopyJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"changeset"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/ChangeSetJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"mcp_connection"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/McpConnectionJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"session_title"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/SessionTitleJobResult"},{"type":"null"}]}}}},{"if":{"properties":{"kind":{"const":"session_delete"}},"required":["kind"]},"then":{"properties":{"result":{"anyOf":[{"$ref":"#/components/schemas/SessionDeleteJobResult"},{"type":"null"}]}}}}]}
```

### `Artifact`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `media_type` | string | 是 | - |  |
| `byte_length` | integer | 是 | - |  minimum=0 |
| `filename` | string / null | 否 | - |  |
| `status` | `preparing / ready / unavailable` | 是 | - |  |
| `content_url` | string (uri-reference) | 是 | - |  |
| `origin` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - | 快照产物包含 snapshot_id/run_id；新产物另有 snapshot_role=manifest/file，旧记录可缺省；外部文件产物含 operation_id/run_id/file_stage，人工核对材料另有 reconciled_from |

允许额外字段

### `ArtifactUpload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `file` | string (binary) | 是 | - |  |
| `purpose` | `message / import / evidence` | 否 | "message" |  |
| `session_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `filename` | string | 否 | - |  |

拒绝未声明字段

### `SharePreview`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `preview_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `visibility` | `public / secret` | 是 | "public" |  |
| `description` | string | 否 | 空字符串 | 纳入发布摘要的说明 |
| `content_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `files` | array<object> | 是 | - |  |
| `excluded_artifact_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `expires_at` | string (date-time) | 是 | - |  |

允许额外字段

**`SharePreview.files[]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  |
| `content` | string | 是 | - |  |

### `SharePreviewCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `visibility` | `public / secret` | 否 | "public" |  |
| `description` | string | 否 | - |  |
| `options` | [ExportOptions](api-models-annotated.md#exportoptions) | 是 | - |  |

拒绝未声明字段

### `ShareCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `preview_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `content_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `visibility` | `public / secret` | 否 | "public" |  |
| `credential_ref` | [Id](api-models-annotated.md#id) | 是 | - |  |

拒绝未声明字段

### `RunSnapshot`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `snapshot_version` | integer | 是 | - |  minimum=1 |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |
| `run` | [Run](api-models-annotated.md#run) | 是 | - |  |
| `messages` | array<[Message](api-models-annotated.md#message)> | 是 | - |  |
| `approvals` | array<[Approval](api-models-annotated.md#approval)> | 是 | - |  |
| `invocations` | array<[Invocation](api-models-annotated.md#invocation)> | 是 | - |  |
| `questions` | array<[RunQuestion](api-models-annotated.md#runquestion)> | 是 | - | D38：持久问题及状态 |
| `inputs` | array<[RunInput](api-models-annotated.md#runinput)> | 是 | - | D38：已接受输入及应用状态 |
| `checkpoint_sync` | `unverified / confirmed / mismatch` | 是 | - |  |
| `page_links` | object | 是 | - |  |

允许额外字段

### `RunQuestion`

D38 的持久问题资源，不随 SSE 保留清理删除。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | [Id](api-models-annotated.md#id) | 是 | 问题 ID，答复时作为 question_id |
| `version` | integer，minimum=1 | 是 | 资源版本 |
| `created_at` / `updated_at` | date-time | 是 | UTC 时间 |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | 所属 Run |
| `generation` | integer，minimum=1 | 是 | 发起问题的目标代次 |
| `status` | pending / answer_received / answered / superseded / cancelled | 是 | 已收到答案与已应用答案分别记录 |
| `prompt` | string | 是 | 用户可见问题 |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | 答复 UserInput 的 schema |
| `reason` | string | 是 | 需要输入的原因 |
| `input_id` | [Id](api-models-annotated.md#id) / null | 否 | 已接受答案对应的 RunInput |

### `RunQuestionPage`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | array<[RunQuestion](api-models-annotated.md#runquestion)> | 是 | 固定视图的问题页 |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | 续页游标 |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | 列表快照身份 |

### `RunInputPage`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | array<[RunInput](api-models-annotated.md#runinput)> | 是 | 包括所有输入状态的固定视图 |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | 续页游标 |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | 列表快照身份 |

### `WorkspacePage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Workspace](api-models-annotated.md#workspace)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `SessionPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Session](api-models-annotated.md#session)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `MessagePage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Message](api-models-annotated.md#message)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `MessageHitPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[MessageHit](api-models-annotated.md#messagehit)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `TurnPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Turn](api-models-annotated.md#turn)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `RunPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Run](api-models-annotated.md#run)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `AttemptPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Attempt](api-models-annotated.md#attempt)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `InvocationPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Invocation](api-models-annotated.md#invocation)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `CheckpointPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Checkpoint](api-models-annotated.md#checkpoint)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ArtifactPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Artifact](api-models-annotated.md#artifact)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `JobPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Job](api-models-annotated.md#job)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `Operation`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `generation` | integer / null | 否 | - |  |
| `action_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `normalized_action` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `target` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `execution_context` | [ExecutionContext](api-models-annotated.md#executioncontext) | 是 | - |  |
| `status` | `not_started / running / succeeded / failed / unknown` | 是 | - |  |
| `result` | [JsonValue](api-models-annotated.md#jsonvalue) | 否 | - |  |
| `edited_from_approval_id` | string / null | 否 | - | 产生这次新操作的已编辑审批，便于关联旧提案；未编辑时省略。 |

允许额外字段

**附加约束**

```json
{"oneOf":[{"properties":{"run_id":{"$ref":"#/components/schemas/Id"},"job_id":{"type":"null"}}},{"properties":{"run_id":{"type":"null"},"job_id":{"$ref":"#/components/schemas/Id"}}}]}
```

**`Operation oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `run_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `job_id` | null | 否 | - |  |

**`Operation oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `run_id` | null | 否 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) | 否 | - |  |

### `OperationResolution`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `action_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `outcome` | `confirmed_succeeded / confirmed_not_executed / abort` | 是 | - |  |
| `evidence_artifact_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  minItems=1 |
| `result` | [JsonValue](api-models-annotated.md#jsonvalue) | 条件必填 | - | confirmed_succeeded：Gist/Git 使用对应 JobResult；MCP 使用原生产物；接受变更匹配冻结 file_id/status/after_state；副本文件工具验证效果和前后快照，缺失侧须显式声明 snapshot_status=unavailable 并置空引用；外部文件匹配冻结目标及内容，缺失证据显式声明 artifact_status=unavailable；受控进程可用 null 表示退出码/日志未知，提供的快照须验证全部内容和归属，详见[核对约束](../core-service/features/operations.md)；错误保持 unknown |
| `note` | string | 是 | - |  minLength=1 |

拒绝未声明字段

### `Approval`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `operation_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer / null | 否 | - |  |
| `interrupt_ref` | string / null | 否 | - |  |
| `request_version` | integer | 是 | - |  minimum=1 |
| `action_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `normalized_action` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `target` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `high_risk` | boolean | 是 | - |  |
| `allowed_decisions` | array<`approve / reject / edit`> | 是 | - |  |
| `editable_tool_name` | string / null | 否 | - | 可编辑调用的固定工具名；不能通过 edit 更换工具。 |
| `editable_args` | object / null | 否 | - | 本次完整可编辑参数，提供 edit 时返回。 |
| `argument_schema` | object / null | 否 | - | 冻结的参数 JSON Schema；执行前仍检查实际参数和权限。 |
| `edited_from_approval_id` | string / null | 否 | - | 同一编辑链中的上一份审批。 |
| `allowed_grant_scopes` | array<`none / session / workspace / user`> | 是 | - |  |
| `status` | `pending / approved / rejected / superseded / expired` | 是 | - |  |
| `expires_at` | string (date-time) / null | 是 | - |  |

允许额外字段

**附加约束**

```json
{"oneOf":[{"properties":{"run_id":{"$ref":"#/components/schemas/Id"},"job_id":{"type":"null"}}},{"properties":{"run_id":{"type":"null"},"job_id":{"$ref":"#/components/schemas/Id"}}}]}
```

**`Approval oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `run_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `job_id` | null | 否 | - |  |

**`Approval oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `run_id` | null | 否 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) | 否 | - |  |

### `ApprovalDecision`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `decision` | `approve / reject / edit` | 是 | - |  |
| `action_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `edited_args` | [JsonObject](api-models-annotated.md#jsonobject) / null | 否 | - |  |
| `grant_scope` | `none / session / workspace / user` | 否 | "none" |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"decision":{"const":"edit"}},"required":["decision"]},"then":{"required":["edited_args"],"properties":{"edited_args":{"$ref":"#/components/schemas/JsonObject"}}}},{"if":{"properties":{"decision":{"enum":["reject","edit"]}},"required":["decision"]},"then":{"properties":{"grant_scope":{"const":"none"}}}}]}
```

### `ApprovalDecisionResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `approval` | [Approval](api-models-annotated.md#approval) | 是 | - |  |
| `grant_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `new_approval_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `resume_queued` | boolean | 是 | - |  |

允许额外字段

### `Grant`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `scope` | [Scope](api-models-annotated.md#scope) | 是 | - |  |
| `scope_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `fingerprint` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `target` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `execution_context` | [ExecutionContext](api-models-annotated.md#executioncontext) | 是 | - |  |
| `source_grant_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `revoked_at` | string (date-time) / null | 是 | - |  |
| `expires_at` | string (date-time) / null | 是 | - |  |

允许额外字段

### `Process`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `operation_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `generation` | integer / null | 是 | - |  |
| `execution_context` | [ExecutionContext](api-models-annotated.md#executioncontext) | 是 | - |  |
| `command_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `status` | `starting / running / stopping / exited / failed / recovery_required` | 是 | - |  |
| `started_at` | string (date-time) / null | 否 | - |  |
| `finished_at` | string (date-time) / null | 否 | - |  |
| `exit_code` | integer / null | 是 | - |  |
| `termination_reason` | `completed / cancelled / timeout / budget / error / unknown` / null | 是 | - |  |
| `stdout_artifact_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `stderr_artifact_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `output_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |

允许额外字段

### `ProcessStop`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `expected_generation` | integer / null | 是 | - |  |
| `reason` | string | 否 | - |  |

拒绝未声明字段

### `WorkingCopy`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |   |
| `updated_at` | string (date-time) | 是 | - |   |
| `workspace_id` | [Id](#id) | 是 | - |   |
| `session_id` | [Id](#id) | 是 | - |   |
| `root_path` | string | 是 | - |   |
| `storage_mode` | `workspace` | 否 | workspace | 使用注册工作区目录 |
| `kind` | `worktree / snapshot` | 是 | - |   |
| `base_snapshot_id` | [Id](#id) | 是 | - |   |
| `base_head` | string / null | 否 | - |   |
| `status` | `preparing / ready / failed / unavailable` | 是 | - |   |
| `job_id` | [Id](#id) | 是 | - |   |
| `captured_at` | string (date-time) / null | 是 | - |   |
| `diagnostics` | array<[Diagnostic](#diagnostic)> | 是 | - |   |
| `capture_job_id` | string / null | 否 | null |   |
| `initial_snapshot_id` | string / null | 否 | null |   |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。

### `ChangeFile`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - |  minLength=1 |
| `path` | string | 是 | - |   |
| `old_path` | string / null | 否 | null |   |
| `kind` | `add / modify / delete / rename / binary` | 是 | - |   |
| `before_hash` | string / null | 是 | - |   |
| `after_hash` | string / null | 是 | - |   |
| `binary` | boolean | 否 | false |   |
| `before_state` | [FileState](#filestate) / null | 是 | - |   |
| `after_state` | [FileState](#filestate) / null | 是 | - |   |
| `dependency_file_ids` | array<string> | 否 | - |   |
| `diff_artifact_id` | string / null | 否 | null |   |
| `before_artifact_id` | string / null | 否 | null |   |
| `after_artifact_id` | string / null | 否 | null |   |
| `diff_omitted_reason` | `binary / size_limit / line_limit / metadata_only` / null | 否 | null |   |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。

### `ChangeSet`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - |  minLength=1 |
| `version` | integer | 否 | 1 |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |   |
| `updated_at` | string (date-time) | 是 | - |   |
| `working_copy_id` | string | 是 | - |   |
| `base_snapshot_id` | string | 是 | - |   |
| `proposal_snapshot_id` | string | 是 | - |   |
| `digest` | string | 是 | - |   |
| `status` | `ready` | 是 | - | 快照比较已经完成 |
| `file_count` | integer | 是 | - |  minimum=0 |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。

### `ChangeSetCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `base_snapshot_id` | string / null | 否 | null |   |
| `refresh_target_base` | boolean | 否 | false |   |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。

### `GitOperationCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `action` | `commit / push / pull` | 是 | - |  |
| `target` | string | 是 | - | Registered workspace repository or working-copy ID. |
| `branch` | string | 是 | - |  minLength=1 |
| `expected_head` | string | 是 | - |  minLength=1 |
| `message` | string | 否 | - |  minLength=1 |
| `remote` | string | 否 | - |  |
| `force` | boolean | 否 | false |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"action":{"const":"commit"}},"required":["action"]},"then":{"required":["message"]}},{"if":{"properties":{"action":{"enum":["push","pull"]}},"required":["action"]},"then":{"required":["remote"]}}]}
```

### `OperationPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Operation](api-models-annotated.md#operation)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ApprovalPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Approval](api-models-annotated.md#approval)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `GrantPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Grant](api-models-annotated.md#grant)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ProcessPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Process](api-models-annotated.md#process)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ChangeSetPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[ChangeSet](api-models-annotated.md#changeset)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ChangeFilePage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[ChangeFile](api-models-annotated.md#changefile)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `AgentDefinition`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  minLength=1 |
| `type` | `main / sub` | 是 | - |  |
| `description` | string | 否 | - |  |
| `extends` | `builtin` | 否 | - |  |
| `system_prompt` | string | 否 | - |  |
| `model_ref` | string / null | 否 | - |  |
| `tools` | array<string> | 否 | - |  |
| `skills` | array<string> | 否 | - |  |
| `sub_agents` | array<string> | 否 | - |  |
| `permission` | [Permission](api-models-annotated.md#permission) | 否 | - |  |
| `collaboration_mode` | `none / ultrabuild / deepbuild` | 否 | none | 主 Agent协作策略，接受运行时冻结；子 Agent不得自行选择。 |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"not":{"required":["extends"]}},"then":{"required":["description","system_prompt"]}}]}
```

### `Agent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `definition` | [AgentDefinition](api-models-annotated.md#agentdefinition) | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 是 | - |  |
| `enabled` | boolean | 是 | - |  |
| `effective_tools` | array<string> | 是 | - | 有效声明中已登记的工具；包含已接入的 Git 写工具与 run_workflow。不是具体 Run 的执行许可，仍受模型、角色、运行版本与实时权限限制 |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `AgentCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [AgentDefinition](api-models-annotated.md#agentdefinition) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `enabled` | boolean | 否 | true |  |

拒绝未声明字段

### `AgentPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [AgentDefinition](api-models-annotated.md#agentdefinition) | 否 | - |  |
| `enabled` | boolean | 否 | - |  |

拒绝未声明字段

### `DiscoveredModel`

D41：发现条目不是执行配置。未知能力使用 null，不能补成 false 或虚构上下文上限；用户明确补齐并保存 ModelProfile 后才可用于执行。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"discovered"` | 是 | - | 与 ModelProfile 区分 |
| `name` | string | 是 | - | Provider 的模型调用标识 |
| `display_name` | string / null | 否 | null | Provider 提供的显示名 |
| `max_input_tokens` / `max_output_tokens` | integer / null | 否 | null | 已知时大于 0 |
| `vision` / `tool_calling` / `structured_output` / `reasoning` | boolean / null | 否 | null | 明确 false 与未知值区分 |
| `image_media_types` | array<string> / null | 否 | null | 未报告时为 null |
| `capability_source` | `"discovered"` | 否 | discovered | 发现所得 |
| `source` | `"provider"` | 否 | provider | 端点声明，不代表实测或静态资料 |

拒绝未声明字段。GET 模型列表可混合已声明 ModelProfile 与此结构；发现 Job 只返回此结构，保存执行配置仍使用严格 ModelProfile。

### `ModelProfile`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  minLength=1 |
| `context_window_tokens` | integer | 是 | - | 共享输入/输出总窗口，须大于 max_output_tokens |
| `max_output_tokens` | integer | 是 | - | 大于 0；输出请求上限，从总上下文窗口中预留此值 |
| `vision` | boolean | 是 | - | 用户对具体模型的图片输入声明，优先于 LangChain 集成目录/静态资料 |
| `tool_calling` | boolean | 是 | - |  |
| `structured_output` | boolean | 是 | - |  |
| `reasoning` | boolean | 否 | false | 模型思考能力声明，配置强度或档位列表时须为 true |
| `reasoning_effort` | string / null | 否 | null | 请求强度；省略或 null 使用 Provider 默认。格式为小写字母开头、后续字母/数字/下划线/连字符，总长 1–32 |
| `reasoning_effort_levels` | array<string> | 否 | [] | 用户声明的模型可选档位，不重复；空列表表示未知。非空时请求强度必须在列表中 |
| `image_media_types` | array<string> | 否 | - |  |
| `capability_source` | `declared / discovered / tested` | 否 | - |  |

拒绝未声明字段

### `EmbeddingProfile`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `base_url` | string (uri) | 是 | - |  |
| `model` | string | 是 | - |  minLength=1 |
| `dimensions` | integer | 是 | - | 期望返回的向量/Store 索引宽度，minimum=1 |
| `request_dimensions` | integer / null | 否 | - | D42：仅非空配置时发送 API 参数，必须等于 dimensions |
| `credential_ref` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

拒绝未声明字段

### `ProviderIntegration`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| id | string | 是 | - | 稳定接入类型 ID；小写字母/数字开头，后续可含连字符，最长 80 |
| name | string | 是 | - | 官方目录中的名称 |
| built_in | true | 否 | true | 服务维护的内置类型，不等于已配置端点 |
| kind | native_sdk / protocol / alias | 是 | - | 原生 SDK、兼容协议或显式历史别名 |
| package | string | 是 | - | 原生集成包身份，不是安装验证结果 |
| import_path | string | 是 | - | 已核实类路径；目录读取不会导入类 |
| documentation_url | string (uri) | 是 | - | 一手说明或上游链接 |
| implementation_status | available / pending | 是 | - | 适配器实现状态；不表示账户、依赖平台或模型真实就绪 |
| supported_protocols | array<ProviderProtocol> | 是 | - | 当前可执行协议；pending 时为空，不自动退回其他协议 |
| default_base_urls | object<ProviderProtocol, string> | 否 | {} | 可选建议根地址，未填写的部署 URL 必须由用户提供 |
| alias_of | string / null | 否 | null | 显式映射到的目录 ID；如历史 ChatAnthropicTools 转到 ChatAnthropic |
| constraints | array<string> | 否 | [] | 必要依赖、特殊构造、平台或现有实现限制 |

ProviderProtocol 为 openai_chat / openai_responses / anthropic_messages / google_genai / ollama_chat / cohere_chat。后三个原生协议须选择相应内置 SDK 和已安装环境；前三种自定义协议配置保持兼容。这里没有模型 vision 等能力字段，不能以目录标注约束具体模型。

### `ProviderIntegrationCatalog`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| revision | string | 是 | 随服务发布的目录修订标识 |
| source_url | string (uri) | 是 | 所依据的 LangChain 官方聊天目录 |
| items | array<[ProviderIntegration](#providerintegration)> | 是 | 完整有限目录，无分页字段；目前 83 项 |

### `AzureOpenAIOptions`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `api_version` | string | 是 | - | 有效日期的 YYYY-MM-DD 或 YYYY-MM-DD-preview；不自动选择版本，格式合法不代表远端支持 |

拒绝未声明字段。仅 AzureChatOpenAI 可使用此配置，详细路由与能力边界见 [Azure 接入](../providers/azure-openai.md)。

### `ShroudOptions`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `agent_id` | string | 是 | - | Shroud Agent 身份；受限 ASCII 标识符，不允许冒号或控制字符 |
| `upstream_provider` | string | 是 | - | 显式网关上游，写入 X-Shroud-Provider；不是 CoreService 本地 Provider ID |

仅 integration_id=1claw 允许此对象；credential_ref 存 Agent API Key 引用。上游凭据/计费须预先配置，见 [Shroud 接入](../providers/shroud-provider.md)。

### `CloudflareOptions`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| account_id | string | 是 | 32 位小写十六进制 Cloudflare 账号 ID；不是密钥，参与路径、激活和运行冻结 |

拒绝未声明字段。仅 chatcloudflareworkersai 允许；凭据引用仍使用 ProviderDefinition.credential_ref。见[接入说明](../providers/cloudflare-sdk.md)。

### `ProviderDefinition`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  minLength=1 |
| `protocol` | `openai_chat` / `openai_responses` / `anthropic_messages` / `google_genai` / `ollama_chat` / `cohere_chat` / `contextual_generate` / `runpod_jobs` / `kinetica_sql` / `google_vertex` / `anthropic_vertex` / `bedrock_converse` / `watsonx_chat` / `oci_chat` / `oci_deployment` / `apple_foundation` / `kalibr_router` / `spendguard` | 是 | - |  |
| `integration_id` | string / null | 否 | null | 内置类型 ID；必须已实现并支持所选 protocol，省略/null 维持旧协议配置且不序列化该字段 |
| `sdk_runtime_ref` | string / null | 否 | null | 独立 SDK worker 的已安装环境引用，格式 sdk_ 加 64 位小写十六进制；当前 70 项 worker 必填，列表见 [SDK 矩阵](../providers/sdk-runtimes.md)。核心客户端含 AzureChatOpenAI 不得填写非空值；省略/null 不序列化 |
| `base_url` | string (uri) | 是 | - | 显式端点；目录默认地址不会自动覆盖 |
| `azure_openai` | [AzureOpenAIOptions](#azureopenaioptions) / null | 条件必填 | null | integration_id=azurechatopenai 时必须为对象，其他类型仅允许省略/null；省略/null 不序列化。部署名与资源根/API 版本必须明确配置 |
| `cloudflare` | [CloudflareOptions](#cloudflareoptions) / null | 条件必填 | null | 仅 chatcloudflareworkersai 必须为对象并配套 SDK 引用；其他类型只能省略/null；省略/null 不序列化 |
| `shroud` | [ShroudOptions](#shroudoptions) / null | 条件必填 | null | 仅 1claw 必须为对象，其他类型仅可省略/null；省略/null 不序列化，参与目标冻结与项目激活 |
| `abso` | [AbsoOptions](#absooptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `vertex` | [VertexOptions](#vertexoptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `bedrock` | [BedrockOptions](#bedrockoptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `watsonx` | [WatsonxOptions](#watsonxoptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `oci` | [OCIOptions](#ocioptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `kalibr` | [KalibrOptions](#kalibroptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `spendguard` | [SpendGuardOptions](#spendguardoptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `cloud_identity` | [CloudIdentityOptions](#cloudidentityoptions) / null | 条件必填 | null | 仅适用于对应接入类型；省略/null 不序列化；参与冻结与目标授权，见字段说明 |
| `credential_ref` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `model_profiles` | array<[ModelProfile](api-models-annotated.md#modelprofile)> | 是 | - |  |
| `embedding_profile` | [EmbeddingProfile](api-models-annotated.md#embeddingprofile) / null | 否 | - |  |
| `fallback_model_refs` | array<string> | 否 | - |  |

拒绝未声明字段

cohere_chat 要求 integration_id=chatcohere 及已安装 SDK 引用；reasoning_effort 支持 none/enabled，分别映射 disabled/enabled，省略保持模型默认。具体能力与严格客户端迁移见 [Cohere 接入](../providers/cohere-sdk.md)。

### `Provider`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `definition` | [ProviderDefinition](api-models-annotated.md#providerdefinition) | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 是 | - |  |
| `enabled` | boolean | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `ProviderCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [ProviderDefinition](api-models-annotated.md#providerdefinition) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `enabled` | boolean | 否 | false |  |

拒绝未声明字段

### `ProviderPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [ProviderDefinition](api-models-annotated.md#providerdefinition) | 否 | - |  |
| `enabled` | boolean | 否 | - |  |

拒绝未声明字段

### `ProviderTest`

D43：test_kind=embedding 时禁止 model_ref，使用 Provider 的 embedding_profile；chat 维持模型选择规则。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `model_ref` | string | 否 | - |  |
| `test_kind` | `chat / embedding` | 否 | "chat" |  |

拒绝未声明字段

### `OAuthTokenValue`

refresh_token 和 expires_at 可以省略，显式 null 拒绝。expires_at 必须为带时区的 date-time 字符串，不接受数字时间戳或无时区时间；输入验证失败不写入凭据，也不回显密钥正文。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `access_token` | string | 是 | - |  minLength=1, writeOnly=true |
| `refresh_token` | string | 否 | - |  minLength=1, writeOnly=true |
| `expires_at` | string (date-time) | 否 | - |  |
| `scopes` | array<string> | 否 | - |  |

拒绝未声明字段

### `CredentialKind`

`provider_api_key / mcp_token / mcp_oauth / search_api_key / github_token`

### `KeyringCredentialCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source` | `"system_keyring"` | 是 | - |  |
| `kind` | [CredentialKind](api-models-annotated.md#credentialkind) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `label` | string | 否 | - |  |
| `secret` | oneOf(string, [OAuthTokenValue](api-models-annotated.md#oauthtokenvalue)) | 是 | - |  writeOnly=true |

拒绝未声明字段

### `EnvironmentCredentialCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source` | `"env"` | 是 | - |  |
| `kind` | [CredentialKind](api-models-annotated.md#credentialkind) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `label` | string | 否 | - |  |
| `env_var` | string | 是 | - |  pattern="^[A-Za-z_][A-Za-z0-9_]*$" |

拒绝未声明字段

### `CredentialCreate`

**联合类型分支**: oneOf([KeyringCredentialCreate](api-models-annotated.md#keyringcredentialcreate), [EnvironmentCredentialCreate](api-models-annotated.md#environmentcredentialcreate))

```json
{"source":"env","kind":"provider_api_key","write_scope":{"scope":"user"},"env_var":"OPENAI_API_KEY"}
```

### `Credential`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `source` | `system_keyring / env` | 是 | - |  |
| `kind` | [CredentialKind](api-models-annotated.md#credentialkind) | 是 | - |  |
| `label` | string | 否 | - |  |
| `env_var` | string / null | 否 | - |  |
| `status` | `available / system_keyring_unavailable / env_missing / unavailable / revoked` | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

拒绝未声明字段

### `SkillDefinition`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  minLength=1, maxLength=64, pattern="^[a-z0-9]+(?:-[a-z0-9]+)*$" |
| `description` | string | 是 | - |  minLength=1, maxLength=1024 |
| `body` | string | 是 | - |  |
| `license` | string | 否 | - |  |
| `compatibility` | string | 否 | - |  minLength=1, maxLength=500 |
| `metadata` | object | 否 | - |  |
| `allowed_tools` | array<string> | 否 | - |  |
| `when_to_use` | string | 否 | - |  |

拒绝未声明字段

### `Skill`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `definition` | [SkillDefinition](api-models-annotated.md#skilldefinition) | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 是 | - |  |
| `enabled` | boolean | 是 | - |  |
| `resource_paths` | array<string> | 是 | - |  |
| `overridden_sources` | array<[ResourceSource](api-models-annotated.md#resourcesource)> | 否 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `SkillCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [SkillDefinition](api-models-annotated.md#skilldefinition) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `enabled` | boolean | 否 | true |  |

拒绝未声明字段

### `SkillPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [SkillDefinition](api-models-annotated.md#skilldefinition) | 否 | - |  |
| `enabled` | boolean | 否 | - |  |

拒绝未声明字段

### `SkillValidation`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `definition` | [SkillDefinition](api-models-annotated.md#skilldefinition) | 是 | - |  |
| `directory_name` | string | 否 | - |  |

拒绝未声明字段

### `ImportPlanCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source_ref` | [SourceReference](api-models-annotated.md#sourcereference) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `conflict_policy` | `reject / rename` | 否 | "reject" |  |

拒绝未声明字段

### `InstallationPlan`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `kind` | `skill / plugin` | 是 | - |  |
| `source_ref` | [SourceReference](api-models-annotated.md#sourcereference) | 是 | - |  |
| `digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `components` | array<[ResourceSource](api-models-annotated.md#resourcesource)> | 是 | - |  |
| `dependencies` | array<string> | 是 | - |  |
| `permissions` | array<string> | 是 | - |  |
| `approval_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |
| `expires_at` | string (date-time) | 是 | - |  |
| `status` | `ready / awaiting_approval / approved / executing / completed / failed / expired` | 是 | - |  |
| `job_id` | [Id](#id) / null | 否 | null | 唯一安装任务 |
| `archive_artifact_id` | [Id](#id) / null | 否 | null | 可下载的冻结 ZIP |

允许额外字段

### `InstallationExecute`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `plan_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `expected_version` | integer | 是 | - |  minimum=1 |

拒绝未声明字段

### `Plugin`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `name` | string | 是 | - |  |
| `package_version` | string | 是 | - |  |
| `package_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 是 | - |  |
| `enabled` | boolean | 是 | - |  |
| `environment_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `components` | array<[ResourceSource](api-models-annotated.md#resourcesource)> | 是 | - |  |
| `status` | `installed / disabled / unavailable` | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `PluginPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `enabled` | boolean | 是 | - |  |

拒绝未声明字段

### `McpAuthConfig`

**联合类型分支**: oneOf(object, object, object)

**`McpAuthConfig oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"none"` | 是 | - |  |

**`McpAuthConfig oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"bearer"` | 是 | - |  |
| `credential_ref` | [Id](api-models-annotated.md#id) | 是 | - |  |

**`McpAuthConfig oneOf[3]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"oauth2"` | 是 | - |  |
| `credential_ref` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `scopes` | array<string> | 否 | - |  |
| `client_id` | string | 否 | - |  |
| `authorization_url` | string (uri) | 否 | - |  |
| `token_url` | string (uri) | 否 | - |  |
| `pkce` | `true` | 否 | true |  |

### `StdioConnectionConfig`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `transport` | `"stdio"` | 是 | - |  |
| `command` | string | 是 | - |  minLength=1 |
| `args` | array<string> | 否 | - |  |
| `env` | object | 否 | - |  |
| `cwd` | string | 否 | - |  |
| `execution_mode` | [ExecutionMode](api-models-annotated.md#executionmode) | 是 | - |  |
| `trusted_host` | boolean | 否 | false |  |
| `workspace_access` | workspace_readonly / workspace_full | 否 | workspace_readonly | 隔离 stdio 的工作副本挂载上限；写挂载须满足会话及 Agent 权限。受信任宿主进程不由此字段提供 OS 隔离。 |
| `network_targets` | array<[NetworkTarget](#networktarget)> | 否 | [] | 隔离 stdio 的获准出口，最多 64 项；空列表不启动出口代理，宿主 stdio 仅接受空列表。 |

拒绝未声明字段

### `NetworkTarget`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `host` | string | 是 | - | 精确 DNS 主机名或 IP，最长 253 字符；拒绝 URL、通配符和内嵌端口，审批前规范化大小写、尾点及 IP 表示。 |
| `port` | integer | 是 | - | 1–65535；与 host 一起构成目标范围。 |
| `allow_private` | boolean | 否 | false | 显式允许目标解析为私网/回环地址；Shell 请求须逐次高危审批。 |

同一规范化 host/port 不得声明互相矛盾的 allow_private。公网上下文仍会检查实际 DNS 地址；CONNECT 内部的 TLS/应用协议由容器客户端处理。

### `HttpConnectionConfig`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `transport` | `streamable_http / sse` | 是 | - |  |
| `url` | string (uri) | 是 | - |  |
| `headers` | object | 否 | - |  |
| `auth` | [McpAuthConfig](api-models-annotated.md#mcpauthconfig) | 是 | - |  |

拒绝未声明字段

### `McpConnectionConfig`

**联合类型分支**: oneOf([StdioConnectionConfig](api-models-annotated.md#stdioconnectionconfig), [HttpConnectionConfig](api-models-annotated.md#httpconnectionconfig))

### `McpServer`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `name` | string | 是 | - |  |
| `description` | string | 否 | - |  |
| `connection` | [McpConnectionConfig](api-models-annotated.md#mcpconnectionconfig) | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 是 | - |  |
| `enabled` | boolean | 是 | - |  |
| `authorization_status` | `not_required / required / pending / authorized / failed` | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `McpServerCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  minLength=1 |
| `description` | string | 否 | - |  |
| `connection` | [McpConnectionConfig](api-models-annotated.md#mcpconnectionconfig) | 是 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `enabled` | boolean | 否 | false |  |

拒绝未声明字段

### `McpServerPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 否 | - |  minLength=1 |
| `description` | string | 否 | - |  |
| `connection` | [McpConnectionConfig](api-models-annotated.md#mcpconnectionconfig) | 否 | - |  |
| `enabled` | boolean | 否 | - |  |

拒绝未声明字段

### `McpConnection`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `server_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `execution_context` | [ExecutionContext](api-models-annotated.md#executioncontext) | 是 | - |  |
| `status` | `disconnected / connecting / ready / idle / failed / closing` | 是 | - |  |
| `protocol_version` | string / null | 否 | - |  |
| `job_id` | [Id](#id) / null | 否 | null | 持久启动任务，包含审批和启动结果核对 |
| `last_error` | [Diagnostic](api-models-annotated.md#diagnostic) / null | 否 | - |  |

允许额外字段

### `McpConnectionCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `execution_context` | [ExecutionContext](api-models-annotated.md#executioncontext) | 是 | - |  |

拒绝未声明字段

### `McpTool`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `server_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `name` | string | 是 | - |  |
| `qualified_name` | string | 是 | - |  |
| `description` | string | 否 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) / null | 否 | - |  |
| `enabled` | boolean | 是 | - |  |
| `catalog_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `catalog_approved` | boolean | 是 | - |  |
| `annotations` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |

允许额外字段

### `McpToolPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `enabled` | boolean | 是 | - |  |
| `catalog_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |

拒绝未声明字段

### `AuthorizationCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `scopes` | array<string> | 否 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

拒绝未声明字段

### `Authorization`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `server_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `status` | `pending / authorized / denied / failed / expired` | 是 | - |  |
| `authorization_url` | string (uri) / null | 是 | - |  |
| `expires_at` | string (date-time) | 是 | - |  |
| `credential_ref` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `callback_url` | string (uri) | 是 | - | 服务器稳定回调地址；每个事务仍由单次 state 唯一识别，不应自行拼接地址。 |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `OAuthCallbackResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `authorization_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `status` | `authorized / denied / failed` | 是 | - |  |
| `message` | string | 是 | - |  |

允许额外字段

### `Memory`

`source_ids` 是来源标识集合，不限于会话 ID。即时记忆工具记录当前会话、Run 和命中的用户消息 ID，`source_digest` 绑定逻辑工具调用、消息版本及原文引用。既有手工创建和自动提取仍沿用各自来源规则；字段类型与必填性不变。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `scope` | `user / workspace` | 是 | - |  |
| `scope_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `content` | string | 是 | - |  |
| `category` | `preference / structure / decision / constraint` | 是 | - |  |
| `confidence` | number | 是 | - |  minimum=0, maximum=1 |
| `source_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `source_digest` | [Digest](api-models-annotated.md#digest) / null | 否 | - |  |
| `never_forget` | boolean | 是 | - |  |
| `status` | `active / superseded / expired` | 是 | - |  |
| `supersedes` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

允许额外字段

### `MemoryCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `scope` | `user / workspace` | 否 | - |  |
| `workspace_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `content` | string | 是 | - |  minLength=1 |
| `category` | `preference / structure / decision / constraint` | 是 | - |  |
| `never_forget` | boolean | 否 | false |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"scope":{"const":"workspace"}},"required":["scope"]},"then":{"required":["workspace_id"],"properties":{"workspace_id":{"$ref":"#/components/schemas/Id"}}}}]}
```

### `MemoryPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `content` | string | 否 | - |  minLength=1 |
| `category` | `preference / structure / decision / constraint` | 否 | - |  |
| `never_forget` | boolean | 否 | - |  |
| `status` | `active / superseded / expired` | 否 | - |  |

拒绝未声明字段

### `MemorySearch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `query` | string | 是 | - |  minLength=1 |
| `scope` | `user / workspace` | 是 | - |  |
| `workspace_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `mode` | `auto / keyword / semantic` | 否 | "auto" |  |
| `limit` | integer | 否 | 5 |  minimum=1, maximum=100 |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"scope":{"const":"workspace"}},"required":["scope"]},"then":{"required":["workspace_id"],"properties":{"workspace_id":{"$ref":"#/components/schemas/Id"}}}}]}
```

### `MemorySearchResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `mode` | `keyword / semantic` | 是 | - |  |
| `items` | array<object> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

**`MemorySearchResult.items[]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `memory` | [Memory](api-models-annotated.md#memory) | 是 | - |  |
| `score` | number / null | 是 | - |  |

### `Context`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `context_epoch` | integer | 是 | - |  minimum=0 |
| `model_ref` | string / null | 否 | - |  |
| `message_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `memory_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `skill_names` | array<string> | 是 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 是 | - |  |
| `max_input_tokens` | integer / null | 是 | - | 本次实际可用输入额度，为窗口减去本次输出预留 |
| `context_window_tokens` | integer / null | 否 | null | 本次调用的总上下文窗口；未取得模型容量时为 null |
| `max_output_tokens` | integer / null | 否 | null | 本次模型调用实际输出上限，可能因摘要/意图而缩小 |
| `reasoning_effort` | string / null | 否 | null | 本次实际调用请求的强度；null 表示未指定，不猜测 Provider 最终选择 |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |
| `attempt_id` | Id / null | 否 | null | 本次原生模型尝试 |
| `input_digest` | [Digest](#digest) | 否 | - | 观察到的原生输入摘要 |
| `message_sources` | array<[ContextSource](#contextsource)> | 否 | [] | 原始消息版本及摘要 |
| `memory_sources` | array<[ContextSource](#contextsource)> | 否 | [] | 实际使用的记忆版本及正文摘要 |
| `agent_sources` | array<[ContextSource](#contextsource)> | 否 | [] | 实际使用的 Agent 定义及其内置继承来源版本/摘要 |
| `skill_sources` | array<[ContextSource](#contextsource)> | 否 | [] | 已激活且实际注入本次模型输入的 Skill 资源版本 |
| `instruction_sources` | array<[ContextSource](#contextsource)> | 否 | [] | 实际使用的作用域 AGENTS.md 不可变产物，可经 Artifact 接口读取 |
| `estimated_input_tokens` | integer / null | 否 | null | 独立于 provider usage 的原生输入估算，包含消息、工具定义及响应格式；明细见 diagnostics |

允许额外字段

### `ContextHistoryPage`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | array<[Context](#context)> | 是 | 按会话上下文版本升序返回的已捕获输入 |
| `next_version` | integer | 是 | 下一次请求的 `after_version`，空页保持原水位 |
| `has_more` | boolean | 是 | 当前水位之后是否还有记录 |

同一模型尝试的用量更新会提升其版本；客户端按 Context ID 合并新版本，不应把更新误记为一次新输入。该接口读取已有来源记录，不保存原始提示词副本。

### `CompressionPreview`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `preview_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `context_version` | integer | 是 | - |  minimum=1 |
| `source_message_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `summary` | string | 是 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 否 | - | 摘要模型实际用量；未报告的值为 null |
| `tokens_before` | integer | 是 | - |  minimum=0 |
| `tokens_after` | integer | 是 | - |  minimum=0 |
| `expires_at` | string (date-time) | 是 | - |  |

允许额外字段

### `ContextCompression`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `action` | `preview / apply` | 是 | - |  |
| `expected_context_version` | integer | 是 | - |  minimum=1 |
| `preview_id` | [Id](api-models-annotated.md#id) | 否 | - |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"action":{"const":"apply"}},"required":["action"]},"then":{"required":["preview_id"]}}]}
```

```json
{"action":"preview","expected_context_version":3}
```

### `CompressionResult`

**联合类型分支**: oneOf(object, object)

**`CompressionResult oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `action` | `"preview"` | 是 | - |  |
| `preview` | [CompressionPreview](api-models-annotated.md#compressionpreview) | 是 | - |  |

**`CompressionResult oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `action` | `"apply"` | 是 | - |  |
| `context` | [Context](api-models-annotated.md#context) | 是 | - |  |
| `effective_at` | `next_turn / next_model_call` | 否 | - | 兼容活动对话在下一模型边界采用，其余在随后接受的 Run 生效 |

### `ContextClear`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_context_version` | integer | 是 | - |  minimum=1 |

拒绝未声明字段

### `ContextClearResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `context` | [Context](api-models-annotated.md#context) | 是 | - |  |
| `effective_at` | `now / next_turn` | 是 | - |  |

允许额外字段

### `Command`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  |
| `description` | string | 是 | - |  |
| `argument_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `available` | boolean | 是 | - |  |

允许额外字段

### `CommandExecute`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | `plan / build / model / tree / fork / export / clear / help / agents / skills / mcp / permissions` | 是 | - |  |
| `args` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `expected_version` | integer | 否 | - |  minimum=1 |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"name":{"const":"plan"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id","expected_version"]}},{"if":{"properties":{"name":{"const":"build"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id","expected_version"]}},{"if":{"properties":{"name":{"const":"model"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{"model_ref":{"type":"string","minLength":1}},"required":["model_ref"],"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id","expected_version"]}},{"if":{"properties":{"name":{"const":"tree"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id"]}},{"if":{"properties":{"name":{"const":"fork"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{"message_id":{"$ref":"#/components/schemas/Id"}},"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id"]}},{"if":{"properties":{"name":{"const":"export"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{"format":{"$ref":"#/components/schemas/FormatSelection"},"include_subagent_details":{"type":"boolean","default":false},"include_artifacts":{"type":"boolean","default":false},"include_images":{"type":"boolean","default":false}},"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id"]}},{"if":{"properties":{"name":{"const":"clear"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false},"session_id":{"$ref":"#/components/schemas/Id"}},"required":["session_id","expected_version"]}},{"if":{"properties":{"name":{"const":"help"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{"command":{"type":"string"}},"additionalProperties":false}}}},{"if":{"properties":{"name":{"const":"agents"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false}}}},{"if":{"properties":{"name":{"const":"skills"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false}}}},{"if":{"properties":{"name":{"const":"mcp"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false}}}},{"if":{"properties":{"name":{"const":"permissions"}},"required":["name"]},"then":{"properties":{"args":{"type":"object","properties":{},"additionalProperties":false}}}}]}
```

```json
{"name":"help","args":{}}
```

### `CommandResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `data / run / job / preview` | 是 | - |  |
| `data` | [JsonValue](api-models-annotated.md#jsonvalue) | 是 | - |  |
| `resource_url` | string (uri-reference) / null | 是 | - |  |

允许额外字段

### `CatalogItem`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `name` | string | 是 | - |  |
| `description` | string | 是 | - |  |
| `qualified_name` | string | 否 | - |  |
| `available` | boolean | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 否 | - |  |
| `diagnostics` | array<[Diagnostic](#diagnostic)> | 否 | [] | 当前目录项的来源、配置或可用性诊断。 |

允许额外字段

### `AgentPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Agent](api-models-annotated.md#agent)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ProviderPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Provider](api-models-annotated.md#provider)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `ModelPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[ModelProfile](api-models-annotated.md#modelprofile) / [DiscoveredModel](api-models-annotated.md#discoveredmodel)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `SkillPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Skill](api-models-annotated.md#skill)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `PluginPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Plugin](api-models-annotated.md#plugin)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `McpServerPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[McpServer](api-models-annotated.md#mcpserver)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `McpConnectionPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[McpConnection](api-models-annotated.md#mcpconnection)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `McpToolPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[McpTool](api-models-annotated.md#mcptool)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `MemoryPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Memory](api-models-annotated.md#memory)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `CommandPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Command](api-models-annotated.md#command)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `CatalogPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[CatalogItem](api-models-annotated.md#catalogitem)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `Binding`

**联合类型分支**: oneOf(object, object)

**`Binding oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `from` | string | 是 | - |  pattern="^/(input\|state\|nodes\|output)(/.*)?$" |

**`Binding oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `value` | [JsonValue](api-models-annotated.md#jsonvalue) | 是 | - |  |

### `ErrorPolicy`

**联合类型分支**: oneOf(object, object)

**`ErrorPolicy oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `mode` | `pause / terminate` | 是 | - |  |

**`ErrorPolicy oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `mode` | `"skip"` | 是 | - |  |
| `replacement_output` | [JsonValue](api-models-annotated.md#jsonvalue) | 是 | - |  |

### `AgentNode`

D49：可选 join=`all/any`，存在多个前向前驱时必须显式指定，登记的循环回边另行处理。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"agent"` | 是 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `bindings` | object | 是 | - |  |
| `permission` | [Permission](api-models-annotated.md#permission) | 否 | - |  |
| `timeout_seconds` | integer | 否 | - |  minimum=1 |
| `on_error` | [ErrorPolicy](api-models-annotated.md#errorpolicy) | 否 | - |  |
| `state_writes` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `agent_ref` | string | 是 | - |  minLength=1 |
| `model_ref` | string / null | 是 | - |  |
| `tools` | array<string> | 是 | - |  |
| `prompt` | string | 否 | - |  |

拒绝未声明字段

### `BranchNode`

D49：可选 join=`all/any`，存在多个前向前驱时必须显式指定，登记的循环回边另行处理。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"branch"` | 是 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 否 | - |  |
| `bindings` | object | 是 | - |  |
| `permission` | [Permission](api-models-annotated.md#permission) | 否 | - |  |
| `timeout_seconds` | integer | 否 | - |  minimum=1 |
| `on_error` | [ErrorPolicy](api-models-annotated.md#errorpolicy) | 否 | - |  |
| `state_writes` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `rules` | array<object> | 是 | - |  minItems=1 |
| `default_to` | string | 是 | - |  minLength=1 |

拒绝未声明字段

**`BranchNode.rules[]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `when` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `to` | string | 是 | - |  minLength=1 |

### `ApprovalNode`

D49：可选 join=`all/any`，存在多个前向前驱时必须显式指定，登记的循环回边另行处理。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"approval"` | 是 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `bindings` | object | 是 | - |  |
| `permission` | [Permission](api-models-annotated.md#permission) | 否 | - |  |
| `timeout_seconds` | integer | 否 | - |  minimum=1 |
| `on_error` | [ErrorPolicy](api-models-annotated.md#errorpolicy) | 否 | - |  |
| `state_writes` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `prompt` | string | 是 | - |  minLength=1 |
| `decision_field` | string | 是 | - |  minLength=1 |
| `on_reject` | `terminate / pause` | 否 | "terminate" |  |

拒绝未声明字段

### `McpToolNode`

D49：可选 join=`all/any`，存在多个前向前驱时必须显式指定，登记的循环回边另行处理。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"mcp_tool"` | 是 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `bindings` | object | 是 | - |  |
| `permission` | [Permission](api-models-annotated.md#permission) | 否 | - |  |
| `timeout_seconds` | integer | 否 | - |  minimum=1 |
| `on_error` | [ErrorPolicy](api-models-annotated.md#errorpolicy) | 否 | - |  |
| `state_writes` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `server_ref` | string | 是 | - |  minLength=1 |
| `tool_name` | string | 是 | - |  minLength=1 |

拒绝未声明字段

### `SubgraphNode`

D49：可选 join=`all/any`，存在多个前向前驱时必须显式指定，登记的循环回边另行处理。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `type` | `"subgraph"` | 是 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `bindings` | object | 是 | - |  |
| `permission` | [Permission](api-models-annotated.md#permission) | 否 | - |  |
| `timeout_seconds` | integer | 否 | - |  minimum=1 |
| `on_error` | [ErrorPolicy](api-models-annotated.md#errorpolicy) | 否 | - |  |
| `state_writes` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `workflow_ref` | string | 是 | - |  minLength=1 |
| `workflow_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |

拒绝未声明字段

### `WorkflowNode`

**联合类型分支**: oneOf([AgentNode](api-models-annotated.md#agentnode), [BranchNode](api-models-annotated.md#branchnode), [ApprovalNode](api-models-annotated.md#approvalnode), [McpToolNode](api-models-annotated.md#mcptoolnode), [SubgraphNode](api-models-annotated.md#subgraphnode))

### `Edge`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `from` | string | 是 | - |  minLength=1 |
| `to` | string | 是 | - |  minLength=1 |

拒绝未声明字段

### `Loop`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `counter` | string | 是 | - |  minLength=1 |
| `entry` | string | 是 | - |  minLength=1 |
| `back_edge` | [Edge](api-models-annotated.md#edge) | 是 | - |  |
| `initial` | `0` | 否 | 0 |  |
| `max_iterations` | integer | 是 | - |  minimum=1 |
| `on_exhausted` | `"pause"` | 否 | "pause" |  |

拒绝未声明字段

### `Reducer`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `replace / merge_disjoint / unique_by_id` | 是 | - |  |
| `id_field` | string | 否 | "id" |  |

拒绝未声明字段

### `WorkflowDocument`

D50：可选 initial_state 为 JSON 对象，默认 `{}`；必须满足 state_schema，不填充 schema.default。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"zeek.workflow/1"` | 是 | - |  |
| `id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `version` | string | 是 | - |  minLength=1 |
| `$defs` | object | 否 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `output_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `state_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `reducers` | object | 否 | - |  |
| `nodes` | object | 是 | - |  |
| `edges` | array<[Edge](api-models-annotated.md#edge)> | 是 | - |  |
| `loops` | array<[Loop](api-models-annotated.md#loop)> | 否 | - |  |
| `entry` | string | 是 | - |  minLength=1 |
| `output_bindings` | object | 是 | - |  |
| `display` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |

拒绝未声明字段

```json
{"schema_version":"zeek.workflow/1","id":"reviewed-note","version":"1.0.0","$defs":{"Topic":{"type":"object","required":["topic"],"properties":{"topic":{"type":"string","minLength":1}},"additionalProperties":false},"Draft":{"type":"object","required":["text"],"properties":{"text":{"type":"string"}},"additionalProperties":false},"Score":{"type":"object","required":["accepted"],"properties":{"accepted":{"type":"boolean"}},"additionalProperties":false},"Decision":{"type":"object","required":["approved"],"properties":{"approved":{"type":"boolean"}},"additionalProperties":false}},"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"state_schema":{"type":"object","properties":{"reports":{"type":"object","additionalProperties":{"type":"string"}}},"additionalProperties":false},"reducers":{"reports":{"kind":"merge_disjoint"}},"entry":"draft","nodes":{"draft":{"type":"agent","agent_ref":"builtin:build","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"topic":{"from":"/input/topic"}},"prompt":"Write a short note for the supplied topic."},"score":{"type":"agent","agent_ref":"builtin:code-reviewer","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Score"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Review the note and return whether it is clear and complete.","on_error":{"mode":"skip","replacement_output":{"accepted":false}}},"route":{"type":"branch","input_schema":{"$ref":"#/$defs/Score"},"bindings":{"accepted":{"from":"/nodes/score/output/accepted"}},"rules":[{"when":{"var":"/input/accepted"},"to":"approve"}],"default_to":"draft"},"approve":{"type":"approval","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Decision"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Approve this note for formatting.","decision_field":"approved","on_reject":"terminate"},"format":{"type":"mcp_tool","server_ref":"local-format","tool_name":"format_note","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/draft/output/text"}}},"summarize":{"type":"subgraph","workflow_ref":"builtin/text-summary@1.0.0","workflow_digest":"sha256:2222222222222222222222222222222222222222222222222222222222222222","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/format/output/text"}},"state_writes":{"reports":{"summary":{"from":"/output/text"}}}}},"edges":[{"from":"draft","to":"score"},{"from":"score","to":"route"},{"from":"approve","to":"format"},{"from":"format","to":"summarize"},{"from":"summarize","to":"END"}],"loops":[{"id":"improve","counter":"improve_iteration","entry":"draft","back_edge":{"from":"route","to":"draft"},"initial":0,"max_iterations":3,"on_exhausted":"pause"}],"output_bindings":{"text":{"from":"/nodes/summarize/output/text"}}}
```

### `Workflow`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `name` | string | 是 | - |  |
| `description` | string | 是 | - |  |
| `source` | [ResourceSource](api-models-annotated.md#resourcesource) | 是 | - |  |
| `enabled` | boolean | 是 | - |  |
| `current_version_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `node_types` | array<`agent / branch / approval / mcp_tool / subgraph`> | 是 | - |  |
| `template_document` | [WorkflowDocument](#workflowdocument) | 否 | - | Plugin 的冻结模板；可原样编译或复制后编辑 |

允许额外字段

### `WorkflowVersion`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | - | Opaque resource identifier. minLength=1 |
| `version` | integer | 是 | - |  minimum=1 |
| `created_at` | string (date-time) | 是 | - |  |
| `updated_at` | string (date-time) | 是 | - |  |
| `workflow_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `document` | [WorkflowDocument](api-models-annotated.md#workflowdocument) | 是 | - |  |
| `document_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `compiled_graph_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `resource_digests` | object | 是 | - |  |
| `compiler_version` | string | 是 | - |  |

允许额外字段

### `WorkflowCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | - |  minLength=1 |
| `description` | string | 否 | - |  |
| `write_scope` | [WriteScope](api-models-annotated.md#writescope) | 是 | - |  |
| `document` | [WorkflowDocument](api-models-annotated.md#workflowdocument) | 是 | - |  |
| `enabled` | boolean | 否 | false |  |

拒绝未声明字段

### `WorkflowPatch`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `name` | string | 否 | - |  minLength=1 |
| `description` | string | 否 | - |  |
| `enabled` | boolean | 否 | - |  |

拒绝未声明字段

### `WorkflowSource`

**联合类型分支**: oneOf(object, object)

**`WorkflowSource oneOf[1]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `format` | `"json"` | 是 | - |  |
| `document` | [WorkflowDocument](api-models-annotated.md#workflowdocument) | 是 | - |  |

**`WorkflowSource oneOf[2]`**

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `format` | `"yaml"` | 是 | - |  |
| `yaml` | string | 是 | - |  minLength=1 |

```json
{"format":"json","document":{"schema_version":"zeek.workflow/1","id":"reviewed-note","version":"1.0.0","$defs":{"Topic":{"type":"object","required":["topic"],"properties":{"topic":{"type":"string","minLength":1}},"additionalProperties":false},"Draft":{"type":"object","required":["text"],"properties":{"text":{"type":"string"}},"additionalProperties":false},"Score":{"type":"object","required":["accepted"],"properties":{"accepted":{"type":"boolean"}},"additionalProperties":false},"Decision":{"type":"object","required":["approved"],"properties":{"approved":{"type":"boolean"}},"additionalProperties":false}},"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"state_schema":{"type":"object","properties":{"reports":{"type":"object","additionalProperties":{"type":"string"}}},"additionalProperties":false},"reducers":{"reports":{"kind":"merge_disjoint"}},"entry":"draft","nodes":{"draft":{"type":"agent","agent_ref":"builtin:build","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"topic":{"from":"/input/topic"}},"prompt":"Write a short note for the supplied topic."},"score":{"type":"agent","agent_ref":"builtin:code-reviewer","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Score"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Review the note and return whether it is clear and complete.","on_error":{"mode":"skip","replacement_output":{"accepted":false}}},"route":{"type":"branch","input_schema":{"$ref":"#/$defs/Score"},"bindings":{"accepted":{"from":"/nodes/score/output/accepted"}},"rules":[{"when":{"var":"/input/accepted"},"to":"approve"}],"default_to":"draft"},"approve":{"type":"approval","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Decision"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Approve this note for formatting.","decision_field":"approved","on_reject":"terminate"},"format":{"type":"mcp_tool","server_ref":"local-format","tool_name":"format_note","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/draft/output/text"}}},"summarize":{"type":"subgraph","workflow_ref":"builtin/text-summary@1.0.0","workflow_digest":"sha256:2222222222222222222222222222222222222222222222222222222222222222","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/format/output/text"}},"state_writes":{"reports":{"summary":{"from":"/output/text"}}}}},"edges":[{"from":"draft","to":"score"},{"from":"score","to":"route"},{"from":"approve","to":"format"},{"from":"format","to":"summarize"},{"from":"summarize","to":"END"}],"loops":[{"id":"improve","counter":"improve_iteration","entry":"draft","back_edge":{"from":"route","to":"draft"},"initial":0,"max_iterations":3,"on_exhausted":"pause"}],"output_bindings":{"text":{"from":"/nodes/summarize/output/text"}}}}
```

### `WorkflowVersionCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source` | [WorkflowSource](api-models-annotated.md#workflowsource) | 是 | - |  |

拒绝未声明字段

### `WorkflowValidation`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source` | [WorkflowSource](api-models-annotated.md#workflowsource) | 是 | - |  |
| `workspace_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

拒绝未声明字段

### `WorkflowConversion`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `source` | `conversation / yaml / graph` | 是 | - |  |
| `target` | `yaml / graph` | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `through_message_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `yaml` | string | 否 | - |  minLength=1 |
| `document` | [WorkflowDocument](api-models-annotated.md#workflowdocument) | 否 | - |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"source":{"const":"conversation"}},"required":["source"]},"then":{"required":["session_id"]}},{"if":{"properties":{"source":{"const":"yaml"}},"required":["source"]},"then":{"required":["yaml"]}},{"if":{"properties":{"source":{"const":"graph"}},"required":["source"]},"then":{"required":["document"]}}]}
```

### `WorkflowConversionResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `document` | [WorkflowDocument](api-models-annotated.md#workflowdocument) / null | 是 | - |  |
| `yaml` | string / null | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |
| `inferred_dependencies` | array<string> | 是 | - |  |
| `requires_confirmation` | `true` | 是 | - |  |

允许额外字段

### `WorkflowRunCreate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `version_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `input` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `debug` | boolean | 否 | false |  |
| `busy_action` | `reject / queue` | 否 | "queue" |  |

拒绝未声明字段

### `Breakpoint`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `graph_path` | array<string> | 是 | - |  |
| `node_id` | string | 是 | - |  minLength=1 |
| `when` | `before / after` | 是 | - |  |

拒绝未声明字段

### `BreakpointSet`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `version` | integer | 是 | - |  minimum=1 |
| `breakpoints` | array<[Breakpoint](api-models-annotated.md#breakpoint)> | 是 | - |  |

允许额外字段

### `BreakpointsUpdate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `breakpoints` | array<[Breakpoint](api-models-annotated.md#breakpoint)> | 是 | - |  |

拒绝未声明字段

### `DebugState`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `superstep` | integer | 是 | - |  minimum=0 |
| `next_nodes` | array<string> | 是 | - |  |
| `values` | [JsonObject](api-models-annotated.md#jsonobject) | 是 | - |  |
| `editable_fields` | array<string> | 是 | - |  |
| `debug_capabilities` | array<`state / step / node_breakpoints / update`> | 是 | - |  |

允许额外字段

### `DebugStep`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `expected_generation` | integer | 是 | - |  minimum=1 |
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |

拒绝未声明字段

### `DebugUpdate`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - |  minimum=1 |
| `expected_generation` | integer | 是 | - |  minimum=1 |
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `mode` | `update / skip` | 是 | - |  |
| `values` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `node_id` | string | 否 | - |  minLength=1 |
| `replacement_output` | [JsonValue](api-models-annotated.md#jsonvalue) | 否 | - |  |

拒绝未声明字段

**附加约束**

```json
{"allOf":[{"if":{"properties":{"mode":{"const":"update"}},"required":["mode"]},"then":{"required":["values"]}},{"if":{"properties":{"mode":{"const":"skip"}},"required":["mode"]},"then":{"required":["node_id","replacement_output"]}}]}
```

### `WorkflowPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[Workflow](api-models-annotated.md#workflow)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `WorkflowVersionPage`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `items` | array<[WorkflowVersion](api-models-annotated.md#workflowversion)> | 是 | - |  |
| `next_cursor` | [Cursor](api-models-annotated.md#cursor) / null | 是 | - |  |
| `snapshot_cursor` | [Cursor](api-models-annotated.md#cursor) | 是 | - |  |

允许额外字段

### `RunEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `status` | [RunStatus](api-models-annotated.md#runstatus) | 是 | - |  |
| `reason` | string / null | 否 | - |  |
| `version` | integer | 是 | - |  minimum=1 |

允许额外字段

### `RunEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `run.created / run.status / run.finished` | 是 | - |  |
| `payload` | [RunEventPayload](api-models-annotated.md#runeventpayload) | 是 | - |  |

允许额外字段

### `AttemptEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `model_ref` | string / null | 否 | - | 本次实际派发的模型引用；非模型尝试或未取得模型信息时为 null |
| `attempt_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `kind` | `graph / model / tool` | 是 | - |  |
| `attempt_number` | integer | 是 | - |  minimum=1 |
| `status` | `running / succeeded / failed / cancelled` | 是 | - |  |
| `supersedes_attempt_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

允许额外字段

### `AttemptEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `attempt.started / attempt.finished` | 是 | - |  |
| `payload` | [AttemptEventPayload](api-models-annotated.md#attempteventpayload) | 是 | - |  |

允许额外字段

### `MessageDeltaEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `block_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `delta_index` | integer | 是 | - |  minimum=0 |
| `text` | string | 是 | - |  |

允许额外字段

### `MessageDeltaEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `message.delta / reasoning.delta` | 是 | - |  |
| `payload` | [MessageDeltaEventPayload](api-models-annotated.md#messagedeltaeventpayload) | 是 | - |  |

允许额外字段

### `MessageCompletedEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `block_id` | [Id](api-models-annotated.md#id) | 否 | - |  |
| `content_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `message_url` | string (uri-reference) | 是 | - |  |

允许额外字段

### `MessageCompletedEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `message.completed` | 是 | - |  |
| `payload` | [MessageCompletedEventPayload](api-models-annotated.md#messagecompletedeventpayload) | 是 | - |  |

允许额外字段

### `MessageFailedEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `error` | [Diagnostic](api-models-annotated.md#diagnostic) | 是 | - |  |
| `effective_attempt_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |

允许额外字段

### `MessageFailedEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `message.failed` | 是 | - |  |
| `payload` | [MessageFailedEventPayload](api-models-annotated.md#messagefailedeventpayload) | 是 | - |  |

允许额外字段

### `ToolCallDeltaEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message_id` | [Id](api-models-annotated.md#id) | 否 | - | 对应持久助手消息；当前服务始终返回 |
| `block_id` | [Id](api-models-annotated.md#id) | 否 | - | 稳定工具内容块 ID，快照和完成消息沿用 |
| `tool_call_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `operation_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `tool_name` | string | 是 | - |  |
| `delta_index` | integer | 是 | - |  minimum=0 |
| `arguments_delta` | string | 是 | - |  |
| `arguments_reset` | boolean | 否 | false | true 时替换已有参数文本，否则追加片段 |
| `source` | `stream / final` | 否 | - | 原生流式输出，或从已完成模型结果补齐 |

允许额外字段

### `ToolCallDeltaEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `tool_call.delta` | 是 | - |  |
| `payload` | [ToolCallDeltaEventPayload](api-models-annotated.md#toolcalldeltaeventpayload) | 是 | - |  |

允许额外字段

### `ToolExecutionEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `tool_call_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `operation_id` | [Id](api-models-annotated.md#id) / null | 是 | - | 只读工具或登记前拒绝的调用可为 null；进入副作用执行时关联真实 Operation。 |
| `tool_name` | string | 是 | - |  |
| `status` | `not_started / running / succeeded / failed / unknown` | 是 | - |  |
| `input` | [JsonObject](api-models-annotated.md#jsonobject) | 否 | - |  |
| `output` | [JsonValue](api-models-annotated.md#jsonvalue) | 否 | - |  |
| `output_artifact_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `error` | [Diagnostic](api-models-annotated.md#diagnostic) / null | 否 | - |  |

允许额外字段

### `ToolExecutionEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `tool.execution` | 是 | - |  |
| `payload` | [ToolExecutionEventPayload](api-models-annotated.md#toolexecutioneventpayload) | 是 | - |  |

允许额外字段

### `SubagentEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `invocation_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `parent_invocation_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `agent_name` | string | 是 | - |  |
| `status` | [RunStatus](api-models-annotated.md#runstatus) | 是 | - |  |
| `summary` | string / null | 否 | - |  |
| `context_url` | string (uri-reference) | 否 | - |  |

允许额外字段

### `SubagentEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `subagent.event` | 是 | - |  |
| `payload` | [SubagentEventPayload](api-models-annotated.md#subagenteventpayload) | 是 | - |  |

允许额外字段

### `PhaseEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `phase` | `context / intent / plan / execute / verify / fix / response` | 是 | - |  |
| `iteration` | integer | 是 | - |  minimum=0 |
| `status` | `started / completed / skipped / failed` | 是 | - |  |
| `reason` | string / null | 否 | - |  |

允许额外字段

### `PhaseEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `phase.change` | 是 | - |  |
| `payload` | [PhaseEventPayload](api-models-annotated.md#phaseeventpayload) | 是 | - |  |

允许额外字段

### `ApprovalEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `approval_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `request_version` | integer | 是 | - |  minimum=1 |
| `operation_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `action_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `status` | `pending / approved / rejected / superseded / expired` | 是 | - |  |

允许额外字段

### `ApprovalEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | anyOf([Id](api-models-annotated.md#id), null) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | anyOf([Id](api-models-annotated.md#id), null) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer 或 null | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `approval.request / approval.resolved` | 是 | - |  |
| `payload` | [ApprovalEventPayload](api-models-annotated.md#approvaleventpayload) | 是 | - |  |

允许额外字段

Run/Job 所有者互斥：Run 分支要求 session_id/run_id/generation 且 job_id 为 null；Job 分支要求 job_id，前三者为 null。

### `InputRequestEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `question_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `prompt` | string | 是 | - |  |
| `input_schema` | [JsonSchemaDocument](api-models-annotated.md#jsonschemadocument) | 是 | - |  |
| `reason` | string | 是 | - |  |

允许额外字段

### `InputRequestEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `input.request` | 是 | - |  |
| `payload` | [InputRequestEventPayload](api-models-annotated.md#inputrequesteventpayload) | 是 | - |  |

允许额外字段

### `InputProgressEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `input_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `status` | `pending / applied / rejected / superseded` | 是 | - |  |
| `applied_generation` | integer / null | 是 | - |  |

允许额外字段

### `InputProgressEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `input.accepted / input.applied` | 是 | - |  |
| `payload` | [InputProgressEventPayload](api-models-annotated.md#inputprogresseventpayload) | 是 | - |  |

允许额外字段

### `CheckpointEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `checkpoint_ref` | [CheckpointRef](api-models-annotated.md#checkpointref) | 是 | - |  |
| `superstep` | integer | 是 | - |  minimum=0 |

允许额外字段

### `CheckpointEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `checkpoint.confirmed` | 是 | - |  |
| `payload` | [CheckpointEventPayload](api-models-annotated.md#checkpointeventpayload) | 是 | - |  |

允许额外字段

### `RecoveryEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `operation_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `reason` | string | 是 | - |  |
| `available_actions` | array<`reconcile / resume / abort`> | 是 | - |  |

允许额外字段

### `RecoveryEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `recovery.required` | 是 | - |  |
| `payload` | [RecoveryEventPayload](api-models-annotated.md#recoveryeventpayload) | 是 | - |  |

允许额外字段

### `UsageEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `model_ref` | string / null | 否 | - | 本次实际派发的模型引用；非模型尝试或未取得模型信息时为 null |
| `usage_record_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 是 | - |  |
| `cumulative` | boolean | 是 | - |  |

允许额外字段

### `UsageEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `token.usage` | 是 | - |  |
| `payload` | [UsageEventPayload](api-models-annotated.md#usageeventpayload) | 是 | - |  |

允许额外字段

### `ContextEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `context_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `source_message_ids` | array<[Id](api-models-annotated.md#id)> | 否 | - |  |
| `tokens_before` | integer / null | 否 | - |  |
| `tokens_after` | integer / null | 否 | - |  |

允许额外字段

### `ContextEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `context.changed / context.compressed` | 是 | - |  |
| `payload` | [ContextEventPayload](api-models-annotated.md#contexteventpayload) | 是 | - |  |

允许额外字段

### `MemoryEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `memory_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `action` | `created / updated / deleted` | 是 | - |  |

允许额外字段

### `MemoryEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `memory.changed` | 是 | - |  |
| `payload` | [MemoryEventPayload](api-models-annotated.md#memoryeventpayload) | 是 | - |  |

允许额外字段

### `ChangeSetEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `changeset_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `status` | string | 是 | - |  |

允许额外字段

### `ChangeSetEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `changeset.changed` | 是 | - |  |
| `payload` | [ChangeSetEventPayload](api-models-annotated.md#changeseteventpayload) | 是 | - |  |

允许额外字段

### `ArtifactEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |
| `media_type` | string | 是 | - |  |
| `byte_length` | integer | 是 | - |  minimum=0 |

允许额外字段

### `ArtifactEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `artifact.created` | 是 | - |  |
| `payload` | [ArtifactEventPayload](api-models-annotated.md#artifacteventpayload) | 是 | - |  |

允许额外字段

### `JobEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `job_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `status` | [JobStatus](api-models-annotated.md#jobstatus) | 是 | - |  |
| `result_url` | string (uri-reference) / null | 否 | - |  |

允许额外字段

### `JobEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `generation` | integer / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `job.status` | 是 | - |  |
| `payload` | [JobEventPayload](api-models-annotated.md#jobeventpayload) | 是 | - |  |

允许额外字段

### `ProcessStatusEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `process_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `status` | `starting / running / stopping / exited / failed / recovery_required` | 是 | - |  |
| `exit_code` | integer / null | 是 | - |  |
| `termination_reason` | string / null | 否 | - |  |

允许额外字段

### `ProcessStatusEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `process.status` | 是 | - |  |
| `payload` | [ProcessStatusEventPayload](api-models-annotated.md#processstatuseventpayload) | 是 | - |  |

允许额外字段

### `ProcessOutputEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `process_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `stream` | `stdout / stderr` | 是 | - |  |
| `output_offset` | integer | 是 | - |  minimum=0 |
| `text` | string | 是 | - |  |
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |

允许额外字段

### `ProcessOutputEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `process.output` | 是 | - |  |
| `payload` | [ProcessOutputEventPayload](api-models-annotated.md#processoutputeventpayload) | 是 | - |  |

允许额外字段

### `McpStatusEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `server_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `authorization_id` | [Id](api-models-annotated.md#id) | 否 | - | OAuth 事务变化时提供，客户端据此重新读取资源。 |
| `tool_id` | [Id](api-models-annotated.md#id) | 否 | - | 工具目录项变化时提供。 |
| `connection_id` | [Id](api-models-annotated.md#id) / null | 否 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `status` | string | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `McpStatusEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `mcp.status` | 是 | - |  |
| `payload` | [McpStatusEventPayload](api-models-annotated.md#mcpstatuseventpayload) | 是 | - |  |

允许额外字段

### `ConfigurationEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `resource_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `resource_kind` | string | 是 | - |  |
| `version` | integer | 是 | - |  minimum=1 |
| `config_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |

允许额外字段

### `ConfigurationEvent`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `turn_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `job_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `generation` | integer / null | 是 | - |  |
| `invocation_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `configuration.changed` | 是 | - |  |
| `payload` | [ConfigurationEventPayload](api-models-annotated.md#configurationeventpayload) | 是 | - |  |

允许额外字段

### `ServerEvent`

One JSON data object inside an SSE frame. The transport remains text/event-stream, not a JSON array.

**联合类型分支**: oneOf([RunEvent](api-models-annotated.md#runevent), [AttemptEvent](api-models-annotated.md#attemptevent), [MessageDeltaEvent](api-models-annotated.md#messagedeltaevent), [MessageCompletedEvent](api-models-annotated.md#messagecompletedevent), [MessageFailedEvent](api-models-annotated.md#messagefailedevent), [ToolCallDeltaEvent](api-models-annotated.md#toolcalldeltaevent), [ToolExecutionEvent](api-models-annotated.md#toolexecutionevent), [SubagentEvent](api-models-annotated.md#subagentevent), [PhaseEvent](api-models-annotated.md#phaseevent), [ApprovalEvent](api-models-annotated.md#approvalevent), [InputRequestEvent](api-models-annotated.md#inputrequestevent), [InputProgressEvent](api-models-annotated.md#inputprogressevent), [CheckpointEvent](api-models-annotated.md#checkpointevent), [RecoveryEvent](api-models-annotated.md#recoveryevent), [UsageEvent](api-models-annotated.md#usageevent), [ContextEvent](api-models-annotated.md#contextevent), [MemoryEvent](api-models-annotated.md#memoryevent), [ChangeSetEvent](api-models-annotated.md#changesetevent), [ArtifactEvent](api-models-annotated.md#artifactevent), [JobEvent](api-models-annotated.md#jobevent), [ProcessStatusEvent](api-models-annotated.md#processstatusevent), [ProcessOutputEvent](api-models-annotated.md#processoutputevent), [McpStatusEvent](api-models-annotated.md#mcpstatusevent), [ConfigurationEvent](api-models-annotated.md#configurationevent))

### `ModelDiscover`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|

拒绝未声明字段

### `PhaseSummary`

`generation` 为正整数或 null，区分引导后的目标代次；旧记录可以未知。`iteration` 在该代次内区分验证/修复轮次，初次验证为 0，第一次修复为 1。阶段身份按 phase/generation/iteration 区分，后续轮次不覆盖旧失败记录。

阶段还可包含 `intent`（IntentDecision 或 null）和 `details`（JSON 对象，默认空）。意图阶段的 details.source 为 deterministic/model；public_outputs 保留该阶段模型公开返回的内容及 attempt_id，不作为普通对话消息注入后续模型。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `phase` | `context / intent / plan / execute / verify / fix / response` | 是 | - |  |
| `iteration` | integer | 是 | - |  minimum=0 |
| `status` | `started / completed / skipped / failed` | 是 | - |  |
| `reason` | string / null | 否 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 是 | - |  |

允许额外字段

### `WorkspaceImportJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"workspace_import"` | 是 | - |  |
| `workspace_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `imported_counts` | object | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `WorkspaceExportJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"workspace_export"` | 是 | - |  |
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |

允许额外字段

### `ForkJobResult`

`root_path` 为就绪副本的实际目录或 null。无有效历史投影时 projection_boundary 允许 null；工作区为空时 working_copy_id/root_path 均为 null。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"fork"` | 是 | - |  |
| `session_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `working_copy_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |
| `projection_boundary` | [Id](api-models-annotated.md#id) / null | 是 | - | 有效投影的最后消息；空投影为 null |

允许额外字段

### `ExportJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"export"` | 是 | - |  |
| `artifact_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `format` | [FormatSelection](api-models-annotated.md#formatselection) | 是 | - |  |

允许额外字段

### `ShareJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"share"` | 是 | - |  |
| `gist_id` | string | 是 | - |  |
| `gist_url` | string (uri) | 是 | - |  |
| `visibility` | `public / secret` | 是 | - |  |

允许额外字段

### `InstallationJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"installation"` | 是 | - |  |
| `resource_kind` | `skill / plugin` | 是 | - |  |
| `installed_resource_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `environment_id` | [Id](api-models-annotated.md#id) / null | 是 | - |  |

允许额外字段

### `GitJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"git"` | 是 | - |  |
| `operation_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `head` | string | 是 | - |  |
| `branch` | string | 是 | - |  |
| `diagnostics` | array<[Diagnostic](#diagnostic)> | 否 | [] | Git 执行或结果恢复期间的诊断。 |

允许额外字段

### `MemoryExtractionJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"memory_extraction"` | 是 | - |  |
| `memory_ids` | array<[Id](api-models-annotated.md#id)> | 是 | - |  |
| `source_digest` | [Digest](api-models-annotated.md#digest) | 是 | - |  |

允许额外字段

### `IndexRebuildJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | index_rebuild | 是 | index_rebuild | Job 类型。 |
| `index_name` | memory_keyword / memory_semantic | 是 | - | 重建的索引。 |
| `items_indexed` | integer | 是 | - | 已完成项数，最小 0。 |
| `items_skipped` | integer | 否 | 0 | 已删除、改变或不活跃的来源项。 |
| `scope` | user / workspace | 否 | user | 本次范围。 |
| `workspace_id` | string / null | 否 | null | 项目范围标识。 |
| `usage` | [Usage](#usage) | 否 | - | 实际 embedding 用量；中断后可能未知。 |
| `diagnostics` | array<[Diagnostic](#diagnostic)> | 否 | [] | 完成或不完整用量诊断。 |

### `IndexRebuild`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `index_name` | memory_keyword / memory_semantic | 是 | - | 关键词或语义索引。 |
| `scope` | user / workspace | 否 | user | 一个任务仅处理指定范围。 |
| `workspace_id` | string / null | 条件 | null | workspace 范围必填；user 范围省略或为 null。 |

### `IndexRebuildCancel`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `expected_version` | integer | 是 | - | 与 Job 的 If-Match 一致，最小 1。 |

### `ProviderTestJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"provider_test"` | 是 | - |  |
| `provider_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `test_kind` | `chat / embedding` | 是 | - |  |
| `valid` | boolean | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |
| `usage` | [Usage](api-models-annotated.md#usage) | 是 | - |  |

允许额外字段

### `ModelDiscoveryJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"model_discovery"` | 是 | - |  |
| `provider_id` | [Id](api-models-annotated.md#id) | 是 | - |  |
| `models` | array<[DiscoveredModel](api-models-annotated.md#discoveredmodel)> | 是 | - |  |
| `diagnostics` | array<[Diagnostic](api-models-annotated.md#diagnostic)> | 是 | - |  |

允许额外字段

### `WorkflowConversionJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"workflow_conversion"` | 是 | - |  |
| `draft` | [WorkflowConversionResult](api-models-annotated.md#workflowconversionresult) | 是 | - |  |
| `usage` | [Usage](#usage) | 否 | 未知 | 草案推断的实际模型用量；未确认的重启前请求保持未知 |

允许额外字段

### `McpConnectionJobResult`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `mcp_connection` | 是 | MCP 连接启动任务 |
| `connection_id` | [Id](#id) | 是 | 会话拥有的连接资源 |
| `status` | `ready / disconnected` | 是 | 历史启动已核对而连接已丢失时返回 disconnected，不重复启动 |

### `JobResult`

**联合类型分支**：[SessionTitleJobResult](#sessiontitlejobresult), [McpConnectionJobResult](#mcpconnectionjobresult), [WorkspaceImportJobResult](#workspaceimportjobresult), [WorkspaceExportJobResult](#workspaceexportjobresult), [ForkJobResult](#forkjobresult), [ExportJobResult](#exportjobresult), [ShareJobResult](#sharejobresult), [InstallationJobResult](#installationjobresult), [GitJobResult](#gitjobresult), [MemoryExtractionJobResult](#memoryextractionjobresult), [IndexRebuildJobResult](#indexrebuildjobresult), [ProviderTestJobResult](#providertestjobresult), [ModelDiscoveryJobResult](#modeldiscoveryjobresult), [WorkflowConversionJobResult](#workflowconversionjobresult), [WorkingCopyJobResult](#workingcopyjobresult), [ChangeSetJobResult](#changesetjobresult), [SessionDeleteJobResult](#sessiondeletejobresult)。

### `JobResume`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| expected_version | integer，minimum=1 | 是 | 当前 Job 资源版本，须与 If-Match 一致 |

拒绝未声明字段。

### `ExportSettings`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| max_bytes | 正整数 | 67108864 | 导出源/集合/结果的服务总量限制 |
| gist_file_bytes | 正整数 | 1048576 | 单个 Gist 文本文件限制 |
| gist_total_bytes | 正整数 | 5242880 | Gist 文本内容及说明合计限制 |
| gist_max_files | 正整数 | 20 | 含主文档的文件数限制 |
| preview_ttl_seconds | 正整数 | 1800 | 接受发布前的预览有效期 |

字段均可省略以使用默认值，拒绝未声明字段。这是服务额度，不是 GitHub 创建上限。

### `ContextSource`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| id | Id | 是 | 消息或记忆 ID，由所在集合区分类型 |
| version | integer，minimum=1 | 是 | 本次采用的来源版本 |
| digest | Digest | 是 | 来源摘要，不包含正文副本 |

拒绝未声明字段。

### `WorkingCopySettings`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `max_file_bytes` | integer | 否 | 67108864 |  minimum=1 |
| `max_files` | integer | 否 | 100000 |  minimum=1 |
| `max_total_bytes` | integer | 否 | 2147483648 |  minimum=1 |
| `prepare_timeout_seconds` | integer | 否 | 300 |  minimum=1 |
| `capture_attempts` | integer | 否 | 3 |  minimum=1 |
| `max_diff_bytes` | integer | 否 | 1048576 |  minimum=1 |
| `max_diff_lines` | integer | 否 | 10000 |  minimum=1 |
| `exclude` | array<string> | 否 | - |   |
| `include` | array<string> | 否 | - |   |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。

### `WorkingCopyJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | const `working_copy` | 否 | working_copy | Job 与结果 kind 必须匹配 |
| `working_copy_id` | string | 是 | - | 准备完成的副本 |
| `snapshot_id` | string | 是 | - | 初始冻结基线 |
| `root_path` | string | 是 | - | 当前成功尝试的可执行目录 |

### `FileState`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `file / directory` | 是 | - |   |
| `digest` | string / null | 否 | null |   |
| `byte_length` | integer / null | 否 | null |   |
| `executable` | boolean / null | 否 | null |   |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。


### `ChangeSetJobResult`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `kind` | `"changeset"` | 是 | "changeset" |   |
| `changeset_id` | string | 是 | - |  minLength=1 |

变更快照用于比较当前工作区与所选基线；文件写入直接发生在工作区。字段组合以当前 OpenAPI 为准。


### `PipelineSettings`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| enabled | boolean | true | 关闭时使用基础对话图，不解析独立意图模型配置 |
| intent | auto / always / off | auto | auto 对无工作区对话或简单问候跳过独立分类；always 要求分类；off 由主 Agent 直接处理 |
| intent_model_ref | string / null | null | 独立意图模型；未配置时使用本轮已冻结主模型 |
| intent_max_output_tokens | integer/null | null | null 继承模型输出上限；显式正整数与模型上限取小；不再限制 4096；推理可能消耗输出预算 |
| verification | VerificationSettings | 默认配置 | 自动检查、项目检查规则和最多三次修复 |

用户/工作区 config.yaml 的 settings.pipeline 按覆盖顺序读取并在接受时冻结。对应配置管理 HTTP 路由的实际交付仍以实施记录为准。

rc.72 将意图阶段额外预算改为可选，默认 null 继承模型配置；显式正整数不再有 4096 上限。旧 Run 和显式配置继续保留，迁移边界见[兼容性记录](../../reference/api/breaking-changes.md)。

### `IntentDecision`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| intent | code_change / question / debug / plan / research | 是 | plan 表示只制定计划；完整实现需求使用 code_change |
| complexity | simple / moderate / complex | 是 | 分类提示，不能授予权限 |
| estimated_files | integer | 是 | 0–100000，估计值 |
| needs_plan | boolean | 是 | 是否建议单独规划；复杂代码改动也会进入规划 |
| needs_verification | boolean | 是 | 验证提示；不能取消实际变更触发的验证 |
| suggested_sub_agents | array<string> | 是 | 最多 64 项；不覆盖用户强制引用或父级允许目录 |
| reason | string | 是 | 1–2048 字符的分类说明 |

分类使用原生结构化输出或工具策略并校验 schema；没有对应模型能力或结果无效时明确失败，不从任意文本猜测结构。

### `VerificationSettings`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| enabled | boolean | true | 是否在执行后进行验证 |
| automatic | boolean | true | checks 为空时，按实际变更选择测试和审查 |
| max_repairs | integer | 3 | 0–3 次自动修复；达到限制后暂停，不因恢复重置 |
| checks | array<VerificationCheck> | [] | 最多 32 项，名称唯一，配置整列表覆盖 |

### `VerificationCheck`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| name | string | 必填 | 1–64 个字母、数字、下划线或短横线 |
| agent | string | 必填 | 允许目录中的专业 Agent 引用 |
| stage | test / review / lint | 必填 | test 先串行完成，review/lint 后并行 |
| instructions | string | 必填 | 具体检查指令，最多 32768 字符 |
| paths | array<string> | ["**"] | 正向 gitwildmatch 选择器，最多 256 项 |
| requires_process | boolean | false | 通过结论是否必须有本子调用的真实成功进程 |
| enabled | boolean | true | 单项开关 |

### `VerificationReport`

| 字段 | 类型 | 说明 |
|---|---|---|
| status | passed / failed / blocked / skipped | 必填；不能用缺少前提冒充失败断言或通过 |
| summary | string | 必填，1–32768 字符的公开结论 |
| findings | array<string> | 必填，最多 64 项；failed 时不能为空 |
| affected_paths | array<string> | 必填，最多 256 个唯一相对路径 |
| dependency_paths | array<string> | 必填，最多 1024 个唯一依赖路径；空集合按任何变更失效 |
| process_ids | array<string> | 必填，最多 256 个实际进程引用，服务核对归属和结果 |

阶段报告还附带快照、配置摘要、实际子调用、进程收据和 stale 标记。具体检查选择、复用与恢复语义见[自动验证](../core-service/features/verification.md)。

### `ForkSettings`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| preview_ttl_seconds | 正整数 | 1800 | 预览有效期；已接受的 Job 继续使用冻结内容 |
| max_preview_messages | 正整数 | 10000 | 原始前缀最多消息数，超过时拒绝而不截断 |
| max_preview_bytes | 正整数 | 16777216 | 前缀及模型结构投影的字节配额 |
| max_tree_sessions | 正整数 | 1000 | 完整会话树的数量配额 |

这些是用户配置中的服务级限制，配置管理接口及动态生效规则继续由 I21 承接。

### `FileBoundary`

| 字段 | 类型 | 说明 |
|---|---|---|
| snapshot_id | Id | 不可变文件快照 |
| message_id / message_version | Id / 正整数，均可 null | 关联消息的已保存版本；仅稳定边界时为空 |
| message_ordinal | 非负整数 | 关联边界的持久消息位置 |
| at_requested_message | boolean | 是否与请求的消息版本有精确关联 |
| digest | Digest | 规范 manifest 的内容摘要 |
| captured_at | date-time | 实际采集时间，不以时间代替消息顺序 |
| kind / head | worktree 或 snapshot / string 或 null | 已保存的 Git 类型与提交信息 |
| manifest_artifact_id / content_url | Id / string，均可 null | manifest 的公开产物引用和下载地址 |

这些边界仅用于查看历史快照。创建分叉共享工作区当前文件，不恢复此处列出的文件内容。

### 历史重放模型的扩展字段

| 字段 | 类型 | 说明 |
|---|---|---|
| id / preview_id / source_run_id / session_id | Id | 预览、原 Run 与会话标识 |
| version / created_at / updated_at | Resource 字段 | 预览版本与创建、更新时间 |
| side_effects / file_differences | Operation[] / ChangeFile[] | 原有完整副作用与文件变化结构 |
| source_version | 正整数 | 接受预览时原 Run 的版本 |
| checkpoint_ref / checkpoint_generation | CheckpointRef / 正整数 | 实际保存的所选边界 |
| impact_digest / expires_at | Digest / date-time | 影响摘要及预览有效期 |
| filesystem_action | keep_current_copy | 重放保留当前文件 |
| working_copy_id / current_snapshot_id | Id 或 null | 当前副本和预览采集的快照 |
| comparison_snapshot_id | Id 或 null | 比较基点，不承诺为检查点时刻的文件状态 |
| comparison_kind | run_baseline / copy_baseline / no_workspace | 验证基线、副本基线或无工作区 |
| changed_paths | string[] | 当前受控内容相对比较基点的变化路径 |
| prior_operation_ids | Id[] | 原 Run 的既往副作用记录，不能当作新执行已完成的收据 |
| warnings | string[] | 重复效果、授权重判及文件边界说明 |

Checkpoint 新增必需的 source_run_id 与 generation。Context 新增默认空数组 checkpoint_sources，元素为 CheckpointRef，标识实际使用的历史原生消息来源；它与消息版本来源分别记录。

### 固定与清空上下文的扩展字段

Context 新增 kind，值为 observed 或 projection，默认 observed。读取接口只返回实际调用的 observed；clear 返回明确标记的空 projection，不含伪造的模型 attempt。ContextClearResult 的 source_context_id 标明原实际记录。



### ContextSettings

自动摘要策略配置，字段、默认值和运行生效边界见[自动摘要与工具输出预览](../core-service/context-execution-evolution.md)。ServiceSettings、SettingsPatch、WorkspaceConfigurationPatch 可表达 context 配置；配置管理 HTTP 的实施状态继续以任务清单为准。


### 语义记忆检索扩展字段

MemorySettings 新增可空 embedding_provider_ref，默认 null，仅允许服务级配置引用已启用的用户级 Provider。WorkspaceConfigurationPatch.memory 明确拒绝此字段。MemorySearchResult 新增 usage，语义搜索报告本次实际 embedding 用量；未发生请求时不把未知值伪造为零。auto 已配置时选择语义搜索，keyword 始终不派发 embedding。


### 自动提取任务扩展字段

MemoryExtractionJobResult 新增 usage 与 diagnostics；重启前未确认的模型用量保持未知。listMemoryJobs 按 session_id/status 筛选并使用冻结分页；Job.run_id 关联来源任务，任务通知也进入所属会话事件流。

## WorkflowNodeEventPayload

工作流逻辑节点的原生步骤进度；所有字段均必填，不包含工具参数、原始输入输出或凭据。

| 字段 | 类型 | 含义 |
|---|---|---|
| workflow_version_id | Id | 执行该节点的不可变工作流版本，显式子图使用自己的版本 |
| graph_path | string[] | 从根工作流到当前图的逻辑子图节点路径，根为 [] |
| node_id | string | 文档中的逻辑节点 ID |
| native_task_id | string | 本次原生步骤任务身份，恢复同一步保持相同身份 |
| stage | execute / complete | 执行并保存结果，或完成校验、State 写入与路由 |
| status | started / completed / waiting / failed / cancelled | 本原生步骤的实际状态 |

## WorkflowNodeEvent

复用事件公共信封：schema_version、event_id、sequence、timestamp、session_id、turn_id、run_id、job_id、generation、invocation_id、attempt_id。type 固定为 workflow.node，payload 为 WorkflowNodeEventPayload。invocation_id/attempt_id 标明驱动该工作流的业务执行记录，native_task_id 标明具体原生节点步骤；它们不是可互换的 ID。

### `InstallationSettings`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `max_files` | integer | 10000 | 最小值 1 |
| `max_file_bytes` | integer | 8388608 | 最小值 1 |
| `max_package_bytes` | integer | 67108864 | 最小值 1 |
| `max_archive_bytes` | integer | 67108864 | 最小值 1 |
| `source_timeout_seconds` | integer | 120 | 最小值 1 |
| `install_timeout_seconds` | integer | 600 | 最小值 1 |
| `plan_ttl_seconds` | integer | 1800 | 最小值 1 |

### `ToolPermissionSettings`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `automatic_level` | Permission | 否 | workspace_full | 自动允许的范围 |
| `max_level` | Permission | 否 | full | 本作用域硬上限，普通审批不能突破 |
| `allowed_tools` | array<string> / null | 否 | null | null 不限制此层工具集合；空数组禁用全部工具；列表不允许重复 |

该结构表示执行时使用的权限快照。会话通过 permission_level 选择权限，服务和工作区设置不再接受 permissions；工具执行同时受 Agent 的权限上限与允许工具范围约束。


## rc.57：Abso 路由配置

ProviderDefinition 新增可选 abso，仅 integration_id=chatabso 时必填。AbsoOptions 包含 fast_model、slow_model 两个非空字符串，表示路由的两个上游候选。Profile.name 是路由名称，不替代候选配置。两个候选都参与激活摘要和运行冻结；旧 Provider 不序列化这个未设置字段。


## rc.58：Contextual 专用协议

ProviderProtocol 增加 contextual_generate，须搭配 integration_id=chatcontextual 和已安装 sdk_runtime_ref。base_url 是 Generate API 根，Profile.name 为用户配置的实际模型名称。内置目录的协议数组及默认端点映射增加此枚举，严格客户端应更新类型。


## rc.59：RunPod 队列协议

ProviderProtocol 增加 runpod_jobs，搭配 integration_id=chatrunpod 和已安装 sdk_runtime_ref。base_url 为队列 API 根，Profile.name 是部署 endpoint ID，须匹配 ^[A-Za-z0-9_-]{1,200}$。目录协议数组与默认端点映射也包含该枚举，严格客户端须同步更新。


## rc.60：Kinetica SQLAssist 协议

ProviderProtocol 增加 kinetica_sql，搭配 integration_id=chatkinetica 与已安装 sdk_runtime_ref。base_url 为明确数据库 JSON API 根；credential_ref 指向 Bearer token；Profile.name 标识所配置服务端模型。SQLAssist 的模型发现返回明确不支持。严格客户端读取目录前同步更新协议枚举。


## rc.61：Vertex 云目标配置

ProviderDefinition 增加可选 vertex，仅 chatvertexai/chatanthropicvertex 必填。VertexOptions.project 和 location 为非空路径段，api_version 为 v1（默认）或 v1beta1。Profile.name 为单个 publisher model ID，匹配 ^[A-Za-z0-9][A-Za-z0-9._@:-]{0,255}$。协议枚举分别 google_vertex/anthropic_vertex；云目标参与激活摘要和运行冻结。旧 Provider 省略字段保持序列化不变。


## rc.62：Bedrock Converse 配置

ProviderDefinition 增加可选 bedrock，仅 chatbedrock 必填。BedrockOptions.region 为 AWS 区域；可选 base_model_id 指定已知基础模型，帮助映射不透明 profile 的参数，不触发自动查询。Profile.name 支持模型 ID/ARN，禁止路径跳转、空白、查询字符和百分号转义。协议为 bedrock_converse；严格客户端更新字段与枚举，旧类型序列化不变。

## rc.67 补齐的模型字段

以下与同版本机器规范保持对应；按模式的必填、认证和运行约束另见各模型的实现说明。

### `AbsoOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `fast_model` | string | 是 | - | minLength=1 |
| `slow_model` | string | 是 | - | minLength=1 |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/abso-sdk.md)。

### `BedrockOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `region` | string | 是 | - | pattern="^[a-z]{2}(?:-[a-z0-9]+)+-\\d+$" |
| `base_model_id` | string / null | 否 | null |  |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/bedrock-sdk.md)。

### `CloudIdentityOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `mode` | `azure_cli` / `azure_client_secret` / `azure_managed_identity` / `google_adc` / `google_service_account` / `aws_profile` / `aws_keys` / `databricks_profile` / `databricks_oauth` | 是 | - |  |
| `sdk_runtime_ref` | string / null | 否 | null |  |
| `tenant_id` | string / null | 否 | null |  |
| `client_id` | string / null | 否 | null |  |
| `profile` | string / null | 否 | null |  |
| `config_path` | string / null | 否 | null |  |
| `credentials_path` | string / null | 否 | null |  |
| `scope` | string / null | 否 | null |  |
| `authority` | string / null | 否 | null |  |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/cloud-identity.md)。

### `ContextSettings`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `automatic_compression` | boolean | 否 | true |  |
| `trigger_fraction` | number | 否 | 0.85 |  |
| `recent_turns` | integer | 否 | 20 | minimum=1 |
| `fact_boundary_turns` | integer | 否 | 50 | minimum=1 |
| `summary_model_ref` | string / null | 否 | null |  |
| `summary_max_output_tokens` | integer | 否 | 2048 | minimum=1 |
| `summary_chunk_tokens` | integer | 否 | 8192 | minimum=1 |
| `tool_preview_chars` | integer | 否 | 2000 | minimum=1 |
| `preview_ttl_seconds` | integer | 否 | 1800 | minimum=1 |

拒绝未声明字段。

具体行为与约束见[实现说明](../core-service/features/context-provenance.md)。

### `KalibrOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `goal` | string | 是 | - | minLength=1 |
| `tenant_id` | string | 是 | - | minLength=1 |
| `paths` | object | 是 | - |  |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/model-wrappers.md)。

### `OCIOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `compartment_id` | string | 是 | - | minLength=1 |
| `dialect` | `generic` / `cohere` / `google` / `openai` / `meta` | 否 | "generic" |  |
| `auth_mode` | `api_key` / `security_token` / `profile` | 否 | "api_key" |  |
| `config_file` | string / null | 否 | null |  |
| `profile` | string | 否 | "DEFAULT" | minLength=1 |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/oci-sdk.md)。

### `SpendGuardOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `model_ref` | string | 是 | - | minLength=1 |
| `tenant_id` | string | 是 | - | minLength=1 |
| `socket_path` | string | 是 | - | minLength=1 |
| `budget_id` | string | 是 | - | minLength=1 |
| `window_instance_id` | string | 是 | - | minLength=1 |
| `unit` | object | 是 | - |  |
| `pricing` | object | 是 | - |  |
| `claim_amount_atomic` | string | 是 | - | pattern="^[1-9][0-9]{0,29}$" |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/model-wrappers.md)。

### `VertexOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `project` | string | 是 | - | pattern="^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" |
| `location` | string | 是 | - | pattern="^[a-z0-9][a-z0-9-]{0,62}$" |
| `api_version` | `v1` / `v1beta1` | 否 | "v1" |  |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/vertex-sdk.md)。

### `WatsonxOptions`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `api_version` | string | 是 | - | pattern="^\\d{4}-\\d{2}-\\d{2}$" |
| `project_id` | string / null | 否 | null |  |
| `space_id` | string / null | 否 | null |  |
| `mode` | `foundation` / `deployment` | 否 | "foundation" |  |
| `auth_mode` | `iam_api_key` / `bearer` | 否 | "iam_api_key" |  |
| `iam_url` | string | 否 | "https://iam.cloud.ibm.com/identity/token" |  |

拒绝未声明字段。

具体行为与约束见[实现说明](../providers/watsonx-sdk.md)。

### `WorkflowNodeEvent`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `schema_version` | `1.0` | 是 | - |  |
| `event_id` | [Id](#id) | 是 | - |  |
| `sequence` | integer | 是 | - | minimum=1 |
| `session_id` | [Id](#id) | 是 | - |  |
| `turn_id` | [Id](#id) / null | 是 | - |  |
| `run_id` | [Id](#id) | 是 | - |  |
| `job_id` | [Id](#id) / null | 是 | - |  |
| `generation` | integer | 是 | - | minimum=1 |
| `invocation_id` | [Id](#id) / null | 是 | - |  |
| `attempt_id` | [Id](#id) / null | 是 | - |  |
| `timestamp` | string | 是 | - |  |
| `type` | `workflow.node` | 是 | - |  |
| `payload` | [WorkflowNodeEventPayload](#workflownodeeventpayload) | 是 | - |  |

具体行为与约束见[实现说明](../core-service/workflow-evolution.md)。

### `WorkflowNodeEventPayload`

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---|---|---|
| `workflow_version_id` | [Id](#id) | 是 | - |  |
| `graph_path` | array&lt;string&gt; | 是 | - |  |
| `node_id` | string | 是 | - | minLength=1 |
| `native_task_id` | string | 是 | - | minLength=1 |
| `stage` | `execute` / `complete` | 是 | - |  |
| `status` | `started` / `completed` / `waiting` / `failed` / `cancelled` | 是 | - |  |

拒绝未声明字段。

具体行为与约束见[实现说明](../core-service/workflow-evolution.md)。


### `SessionDeleteJobResult`

JobResult 新增 kind=session_delete 分支，Job.kind 同步新增该枚举。

| 字段 | 类型 | 含义 |
|---|---|---|
| kind | session_delete | 固定判别字段 |
| session_id | string | 被清理会话 |
| deleted_messages | integer ≥ 0 | 删除的无剩余引用消息数 |
| retained_shared_messages | integer ≥ 0 | 仍被引用而保留的消息数 |
| deleted_artifacts | integer ≥ 0 | 回收产物记录数 |
| deleted_snapshots | integer ≥ 0 | 回收文件快照数 |
| deleted_blobs | integer ≥ 0 | 最终确认无引用并清理的 digest 数，重试包含已不存在文件 |
| deleted_working_copies | integer ≥ 0 | 完成清理的托管副本数 |

## WorkspaceAvailability

rc.76 工作区目录检查结果，所有字段必需。

| Field | Type | Description |
|---|---|---|
| workspace_id | Id | Registered workspace |
| workspace_version | integer | Checked workspace version |
| root_path | string | Canonical directory on the CoreService host |
| status | enum | available / missing / inaccessible / changed / unknown |
| checked_at | date-time | Time of server-side check |

## WorkspaceReassociate

| Field | Type | Required | Description |
|---|---|---|---|
| root_path | string, minLength 1 | yes | Existing directory on the CoreService host |

关联操作还需要 If-Match 与 Idempotency-Key；冲突、历史保留和物理目录约束见[专项说明](../../../implementation/core-service/workspace-availability.md)。
