---
status: current
reviewed: 2026-12-19
---

# HTTP · 243 operations · 196 paths

[简体中文](operations.zh-CN.md) · [API guide](api-reference.md) · [OpenAPI 1.0.0-rc.188](../../../contracts/api/openapi/openapi.json)

Expand a group below. See the OpenAPI contract for complete conditions.

<details>
<summary>HyperAgent · 66</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="gethyperagent"></a>getHyperAgent | GET | `/api/v1/hyperagent` |
| <a id="updatehyperagent"></a>updateHyperAgent | PATCH | `/api/v1/hyperagent` |
| <a id="listhypermemories"></a>listHyperMemories | GET | `/api/v1/hyperagent/memories` |
| <a id="gethypermemory"></a>getHyperMemory | GET | `/api/v1/hyperagent/memories/{memory_id}` |
| <a id="revisehypermemory"></a>reviseHyperMemory | POST | `/api/v1/hyperagent/memories/{memory_id}/revise` |
| <a id="forgethypermemory"></a>forgetHyperMemory | POST | `/api/v1/hyperagent/memories/{memory_id}/forget` |
| <a id="confirmhypermemory"></a>confirmHyperMemory | POST | `/api/v1/hyperagent/memories/{memory_id}/confirm` |
| <a id="listhyperconversations"></a>listHyperConversations | GET | `/api/v1/hyperagent/conversations` |
| <a id="gethyperconversation"></a>getHyperConversation | GET | `/api/v1/hyperagent/conversations/{conversation_id}` |
| <a id="deletehyperconversation"></a>deleteHyperConversation | DELETE | `/api/v1/hyperagent/conversations/{conversation_id}` |
| <a id="markhyperconversationread"></a>markHyperConversationRead | POST | `/api/v1/hyperagent/conversations/{conversation_id}/read` |
| <a id="listhyperconversationturns"></a>listHyperConversationTurns | GET | `/api/v1/hyperagent/conversations/{conversation_id}/turns` |
| <a id="listhyperconversationinputs"></a>listHyperConversationInputs | GET | `/api/v1/hyperagent/conversations/{conversation_id}/inputs` |
| <a id="retryhyperconversationturn"></a>retryHyperConversationTurn | POST | `/api/v1/hyperagent/conversations/{conversation_id}/turns/{turn_id}/retry` |
| <a id="listhyperobjectives"></a>listHyperObjectives | GET | `/api/v1/hyperagent/objectives` |
| <a id="createhyperobjective"></a>createHyperObjective | POST | `/api/v1/hyperagent/objectives` |
| <a id="gethyperobjective"></a>getHyperObjective | GET | `/api/v1/hyperagent/objectives/{objective_id}` |
| <a id="gethyperrestorereview"></a>getHyperRestoreReview | GET | `/api/v1/hyperagent/objectives/{objective_id}/restore-review` |
| <a id="listhyperrestorefiles"></a>listHyperRestoreFiles | GET | `/api/v1/hyperagent/objectives/{objective_id}/restore-review/tasks/{task_id}/files` |
| <a id="gethyperobjectivecontext"></a>getHyperObjectiveContext | GET | `/api/v1/hyperagent/objectives/{objective_id}/context` |
| <a id="listhypercontextsources"></a>listHyperContextSources | GET | `/api/v1/hyperagent/objectives/{objective_id}/context/{receipt_id}/sources` |
| <a id="listhypercontextinputpassages"></a>listHyperContextInputPassages | GET | `/api/v1/hyperagent/objectives/{objective_id}/context/{receipt_id}/inputs/{input_id}/passages` |
| <a id="clearhyperobjectivecontext"></a>clearHyperObjectiveContext | POST | `/api/v1/hyperagent/objectives/{objective_id}/context/clear` |
| <a id="listhyperdeliveryoutcomes"></a>listHyperDeliveryOutcomes | GET | `/api/v1/hyperagent/objectives/{objective_id}/deliveries/{delivery_id}/outcomes` |
| <a id="listhyperrequirements"></a>listHyperRequirements | GET | `/api/v1/hyperagent/objectives/{objective_id}/requirements` |
| <a id="gethyperobjectiveprogress"></a>getHyperObjectiveProgress | GET | `/api/v1/hyperagent/objectives/{objective_id}/progress` |
| <a id="listhyperobjectiveinputs"></a>listHyperObjectiveInputs | GET | `/api/v1/hyperagent/objectives/{objective_id}/inputs` |
| <a id="submithyperobjectiveinput"></a>submitHyperObjectiveInput | POST | `/api/v1/hyperagent/objectives/{objective_id}/inputs` |
| <a id="pausehyperobjective"></a>pauseHyperObjective | POST | `/api/v1/hyperagent/objectives/{objective_id}/pause` |
| <a id="withdrawhyperfilehandoff"></a>withdrawHyperFileHandoff | POST | `/api/v1/hyperagent/objectives/{objective_id}/file-handoffs/{rule_id}/withdraw` |
| <a id="resumehyperobjective"></a>resumeHyperObjective | POST | `/api/v1/hyperagent/objectives/{objective_id}/resume` |
| <a id="stophyperobjective"></a>stopHyperObjective | POST | `/api/v1/hyperagent/objectives/{objective_id}/stop` |
| <a id="listhypertargetresolutions"></a>listHyperTargetResolutions | GET | `/api/v1/hyperagent/objectives/{objective_id}/target-resolutions` |
| <a id="resolvehypertarget"></a>resolveHyperTarget | POST | `/api/v1/hyperagent/objectives/{objective_id}/target-resolutions` |
| <a id="listhyperadoptioncandidates"></a>listHyperAdoptionCandidates | GET | `/api/v1/hyperagent/adoption-candidates` |
| <a id="adopthypertask"></a>adoptHyperTask | POST | `/api/v1/hyperagent/objectives/{objective_id}/adoptions` |
| <a id="answerhypertargetresolution"></a>answerHyperTargetResolution | POST | `/api/v1/hyperagent/objectives/{objective_id}/target-resolutions/{resolution_id}/answer` |
| <a id="listhypertaskreports"></a>listHyperTaskReports | GET | `/api/v1/hyperagent/tasks/{task_id}/reports` |
| <a id="gethyperreportreview"></a>getHyperReportReview | GET | `/api/v1/hyperagent/objectives/{objective_id}/reviews/{review_id}` |
| <a id="gethypernotificationpreferences"></a>getHyperNotificationPreferences | GET | `/api/v1/hyperagent/notification-preferences` |
| <a id="updatehypernotificationpreferences"></a>updateHyperNotificationPreferences | PATCH | `/api/v1/hyperagent/notification-preferences` |
| <a id="gethyperlatestprogressreport"></a>getHyperLatestProgressReport | GET | `/api/v1/hyperagent/objectives/{objective_id}/latest-progress-report` |
| <a id="listhypernotifications"></a>listHyperNotifications | GET | `/api/v1/hyperagent/notifications` |
| <a id="listhypernotificationsources"></a>listHyperNotificationSources | GET | `/api/v1/hyperagent/notifications/{notification_id}/sources` |
| <a id="markhypernotificationread"></a>markHyperNotificationRead | POST | `/api/v1/hyperagent/notifications/{notification_id}/read` |
| <a id="listhypertasks"></a>listHyperTasks | GET | `/api/v1/hyperagent/tasks` |
| <a id="gethypertask"></a>getHyperTask | GET | `/api/v1/hyperagent/tasks/{task_id}` |
| <a id="listhypertaskinstructions"></a>listHyperTaskInstructions | GET | `/api/v1/hyperagent/tasks/{task_id}/instructions` |
| <a id="gethyperinstructionsource"></a>getHyperInstructionSource | GET | `/api/v1/hyperagent/sessions/{session_id}/instructions/{message_id}/source` |
| <a id="listhyperjointattempts"></a>listHyperJointAttempts | GET | `/api/v1/hyperagent/tasks/{task_id}/joint-attempts` |
| <a id="pausehypertask"></a>pauseHyperTask | POST | `/api/v1/hyperagent/tasks/{task_id}/pause` |
| <a id="resumehypertask"></a>resumeHyperTask | POST | `/api/v1/hyperagent/tasks/{task_id}/resume` |
| <a id="stophypertask"></a>stopHyperTask | POST | `/api/v1/hyperagent/tasks/{task_id}/stop` |
| <a id="detachhypertask"></a>detachHyperTask | POST | `/api/v1/hyperagent/tasks/{task_id}/detach` |
| <a id="updatehypertaskexecutionsettings"></a>updateHyperTaskExecutionSettings | PATCH | `/api/v1/hyperagent/tasks/{task_id}/execution-settings` |
| <a id="sethypertaskpriority"></a>setHyperTaskPriority | PATCH | `/api/v1/hyperagent/tasks/{task_id}/priority` |
| <a id="listhypertaskdependencies"></a>listHyperTaskDependencies | GET | `/api/v1/hyperagent/tasks/{task_id}/dependencies` |
| <a id="gethyperhandofffilesource"></a>getHyperHandoffFileSource | GET | `/api/v1/hyperagent/tasks/{task_id}/handoffs/{handoff_id}/source` |
| <a id="listhyperworkspaceactivity"></a>listHyperWorkspaceActivity | GET | `/api/v1/hyperagent/workspaces/{workspace_id}/activity` |
| <a id="gethyperworkspaceprofile"></a>getHyperWorkspaceProfile | GET | `/api/v1/hyperagent/workspaces/{workspace_id}/profile` |
| <a id="decidehyperworkspacepurpose"></a>decideHyperWorkspacePurpose | POST | `/api/v1/hyperagent/workspaces/{workspace_id}/profile/suggestions/{suggestion_id}/decide` |
| <a id="ensurehyperworkspace"></a>ensureHyperWorkspace | POST | `/api/v1/hyperagent/workspace-registrations` |
| <a id="listhyperworkspaces"></a>listHyperWorkspaces | GET | `/api/v1/hyperagent/workspaces` |
| <a id="gethyperworkspacepolicy"></a>getHyperWorkspacePolicy | GET | `/api/v1/workspaces/{workspace_id}/hyperagent-policy` |
| <a id="updatehyperworkspacepolicy"></a>updateHyperWorkspacePolicy | PATCH | `/api/v1/workspaces/{workspace_id}/hyperagent-policy` |
| <a id="listhyperagents"></a>listHyperAgents | GET | `/api/v1/hyperagent/agents` |

</details>

<details>
<summary>Workspaces · 11</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="getworkspaceavailability"></a>getWorkspaceAvailability | GET | `/api/v1/workspaces/{workspace_id}/availability` |
| <a id="reassociateworkspace"></a>reassociateWorkspace | POST | `/api/v1/workspaces/{workspace_id}/reassociate` |
| <a id="listworkspaces"></a>listWorkspaces | GET | `/api/v1/workspaces` |
| <a id="createworkspace"></a>createWorkspace | POST | `/api/v1/workspaces` |
| <a id="getworkspace"></a>getWorkspace | GET | `/api/v1/workspaces/{workspace_id}` |
| <a id="patchworkspace"></a>patchWorkspace | PATCH | `/api/v1/workspaces/{workspace_id}` |
| <a id="deleteworkspace"></a>deleteWorkspace | DELETE | `/api/v1/workspaces/{workspace_id}` |
| <a id="getworkspaceconfiguration"></a>getWorkspaceConfiguration | GET | `/api/v1/workspaces/{workspace_id}/configuration` |
| <a id="patchworkspaceconfiguration"></a>patchWorkspaceConfiguration | PATCH | `/api/v1/workspaces/{workspace_id}/configuration` |
| <a id="importworkspace"></a>importWorkspace | POST | `/api/v1/workspaces/{workspace_id}/imports` |
| <a id="exportworkspace"></a>exportWorkspace | POST | `/api/v1/workspaces/{workspace_id}/exports` |

</details>

<details>
<summary>Service · 4</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="gethealth"></a>getHealth | GET | `/api/v1/health` |
| <a id="getcapabilities"></a>getCapabilities | GET | `/api/v1/capabilities` |
| <a id="getservicesettings"></a>getServiceSettings | GET | `/api/v1/service/settings` |
| <a id="patchservicesettings"></a>patchServiceSettings | PATCH | `/api/v1/service/settings` |

</details>

<details>
<summary>Sessions · 12</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listsessions"></a>listSessions | GET | `/api/v1/sessions` |
| <a id="createsessionfrommessage"></a>createSessionFromMessage | POST | `/api/v1/sessions` |
| <a id="getsession"></a>getSession | GET | `/api/v1/sessions/{session_id}` |
| <a id="patchsession"></a>patchSession | PATCH | `/api/v1/sessions/{session_id}` |
| <a id="deletesession"></a>deleteSession | DELETE | `/api/v1/sessions/{session_id}` |
| <a id="getsessionactivity"></a>getSessionActivity | GET | `/api/v1/sessions/{session_id}/activity` |
| <a id="stopsession"></a>stopSession | POST | `/api/v1/sessions/{session_id}/stop` |
| <a id="getsessiontree"></a>getSessionTree | GET | `/api/v1/sessions/{session_id}/tree` |
| <a id="previewfork"></a>previewFork | POST | `/api/v1/sessions/{session_id}/fork-previews` |
| <a id="createfork"></a>createFork | POST | `/api/v1/sessions/{session_id}/forks` |
| <a id="listcheckpoints"></a>listCheckpoints | GET | `/api/v1/sessions/{session_id}/checkpoints` |
| <a id="getcheckpointdetails"></a>getCheckpointDetails | GET | `/api/v1/sessions/{session_id}/checkpoints/{checkpoint_id}` |

</details>

<details>
<summary>Jobs · 3</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="getsessiontitlejob"></a>getSessionTitleJob | GET | `/api/v1/sessions/{session_id}/title-job` |
| <a id="getjob"></a>getJob | GET | `/api/v1/jobs/{job_id}` |
| <a id="resumejob"></a>resumeJob | POST | `/api/v1/jobs/{job_id}/resume` |

</details>

<details>
<summary>Messages · 3</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listmessages"></a>listMessages | GET | `/api/v1/sessions/{session_id}/messages` |
| <a id="getmessage"></a>getMessage | GET | `/api/v1/messages/{message_id}` |
| <a id="searchmessages"></a>searchMessages | GET | `/api/v1/messages/search` |

</details>

<details>
<summary>Runs · 24</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listturns"></a>listTurns | GET | `/api/v1/sessions/{session_id}/turns` |
| <a id="createturn"></a>createTurn | POST | `/api/v1/sessions/{session_id}/turns` |
| <a id="getturn"></a>getTurn | GET | `/api/v1/turns/{turn_id}` |
| <a id="listsessionruns"></a>listSessionRuns | GET | `/api/v1/sessions/{session_id}/runs` |
| <a id="listturnruns"></a>listTurnRuns | GET | `/api/v1/turns/{turn_id}/runs` |
| <a id="retryturn"></a>retryTurn | POST | `/api/v1/turns/{turn_id}/runs` |
| <a id="getrun"></a>getRun | GET | `/api/v1/runs/{run_id}` |
| <a id="listattempts"></a>listAttempts | GET | `/api/v1/runs/{run_id}/attempts` |
| <a id="getrunoutputrate"></a>getRunOutputRate | GET | `/api/v1/runs/{run_id}/output-rate` |
| <a id="getrunmetrics"></a>getRunMetrics | GET | `/api/v1/runs/{run_id}/metrics` |
| <a id="listruninputs"></a>listRunInputs | GET | `/api/v1/runs/{run_id}/inputs` |
| <a id="submitruninput"></a>submitRunInput | POST | `/api/v1/runs/{run_id}/inputs` |
| <a id="cancelrun"></a>cancelRun | POST | `/api/v1/runs/{run_id}/cancel` |
| <a id="previewresume"></a>previewResume | POST | `/api/v1/runs/{run_id}/resume-previews` |
| <a id="resumerun"></a>resumeRun | POST | `/api/v1/runs/{run_id}/resume` |
| <a id="listinvocations"></a>listInvocations | GET | `/api/v1/runs/{run_id}/invocations` |
| <a id="getinvocation"></a>getInvocation | GET | `/api/v1/invocations/{invocation_id}` |
| <a id="listrunquestions"></a>listRunQuestions | GET | `/api/v1/runs/{run_id}/questions` |
| <a id="listsessiondevelopments"></a>listSessionDevelopments | GET | `/api/v1/sessions/{session_id}/developments` |
| <a id="abandondevelopment"></a>abandonDevelopment | POST | `/api/v1/developments/{development_id}/abandon` |
| <a id="listagenttasks"></a>listAgentTasks | GET | `/api/v1/developments/{development_id}/agent-tasks` |
| <a id="listagenttaskmessages"></a>listAgentTaskMessages | GET | `/api/v1/agent-tasks/{task_id}/messages` |
| <a id="sendagenttaskmessage"></a>sendAgentTaskMessage | POST | `/api/v1/agent-tasks/{task_id}/messages` |
| <a id="cancelagenttask"></a>cancelAgentTask | POST | `/api/v1/agent-tasks/{task_id}/cancel` |

</details>

<details>
<summary>Exports · 3</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="exportsession"></a>exportSession | POST | `/api/v1/sessions/{session_id}/exports` |
| <a id="previewshare"></a>previewShare | POST | `/api/v1/sessions/{session_id}/share-previews` |
| <a id="createshare"></a>createShare | POST | `/api/v1/sessions/{session_id}/shares` |

</details>

<details>
<summary>Artifacts · 4</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listrunartifacts"></a>listRunArtifacts | GET | `/api/v1/runs/{run_id}/artifacts` |
| <a id="uploadartifact"></a>uploadArtifact | POST | `/api/v1/artifacts` |
| <a id="getartifact"></a>getArtifact | GET | `/api/v1/artifacts/{artifact_id}` |
| <a id="getartifactcontent"></a>getArtifactContent | GET | `/api/v1/artifacts/{artifact_id}/content` |

</details>

<details>
<summary>Operations · 6</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listrunoperations"></a>listRunOperations | GET | `/api/v1/runs/{run_id}/operations` |
| <a id="listrununknownoperations"></a>listRunUnknownOperations | GET | `/api/v1/sessions/{session_id}/runs/{run_id}/unknown-operations` |
| <a id="getrununknownoperation"></a>getRunUnknownOperation | GET | `/api/v1/sessions/{session_id}/runs/{run_id}/unknown-operations/{operation_id}` |
| <a id="getoperation"></a>getOperation | GET | `/api/v1/operations/{operation_id}` |
| <a id="resolveoperation"></a>resolveOperation | POST | `/api/v1/operations/{operation_id}/resolutions` |
| <a id="listjoboperations"></a>listJobOperations | GET | `/api/v1/jobs/{job_id}/operations` |

</details>

<details>
<summary>Processes · 4</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listrunprocesses"></a>listRunProcesses | GET | `/api/v1/runs/{run_id}/processes` |
| <a id="getprocess"></a>getProcess | GET | `/api/v1/processes/{process_id}` |
| <a id="listprocessbrowserscreenshots"></a>listProcessBrowserScreenshots | GET | `/api/v1/processes/{process_id}/browser-screenshots` |
| <a id="stopprocess"></a>stopProcess | POST | `/api/v1/processes/{process_id}/stop` |

</details>

<details>
<summary>Events · 2</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="getrunsnapshot"></a>getRunSnapshot | GET | `/api/v1/runs/{run_id}/snapshot` |
| <a id="streamevents"></a>streamEvents | GET | `/api/v1/events` |

</details>

<details>
<summary>Approvals · 6</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listapprovals"></a>listApprovals | GET | `/api/v1/approvals` |
| <a id="getapproval"></a>getApproval | GET | `/api/v1/approvals/{approval_id}` |
| <a id="decideapproval"></a>decideApproval | POST | `/api/v1/approvals/{approval_id}/decisions` |
| <a id="listgrants"></a>listGrants | GET | `/api/v1/grants` |
| <a id="getgrant"></a>getGrant | GET | `/api/v1/grants/{grant_id}` |
| <a id="revokegrant"></a>revokeGrant | DELETE | `/api/v1/grants/{grant_id}` |

</details>

<details>
<summary>Changes · 13</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="getworkingcopy"></a>getWorkingCopy | GET | `/api/v1/working-copies/{copy_id}` |
| <a id="listchangesets"></a>listChangeSets | GET | `/api/v1/working-copies/{copy_id}/changesets` |
| <a id="createchangeset"></a>createChangeSet | POST | `/api/v1/working-copies/{copy_id}/changesets` |
| <a id="getchangeset"></a>getChangeSet | GET | `/api/v1/changesets/{changeset_id}` |
| <a id="listchangefiles"></a>listChangeFiles | GET | `/api/v1/changesets/{changeset_id}/files` |
| <a id="creategitoperation"></a>createGitOperation | POST | `/api/v1/workspaces/{workspace_id}/git-operations` |
| <a id="getworkspacegitchanges"></a>getWorkspaceGitChanges | GET | `/api/v1/workspaces/{workspace_id}/git-changes` |
| <a id="getworkspacegitdiff"></a>getWorkspaceGitDiff | GET | `/api/v1/workspaces/{workspace_id}/git-diff` |
| <a id="getrunchanges"></a>getRunChanges | GET | `/api/v1/runs/{run_id}/changes` |
| <a id="getrunchangediff"></a>getRunChangeDiff | GET | `/api/v1/runs/{run_id}/change-diff` |
| <a id="getsessionfilechanges"></a>getSessionFileChanges | GET | `/api/v1/sessions/{session_id}/file-changes` |
| <a id="getworkspacepreview"></a>getWorkspacePreview | GET | `/api/v1/workspaces/{workspace_id}/preview` |
| <a id="streamworkspacefileevents"></a>streamWorkspaceFileEvents | GET | `/api/v1/workspaces/{workspace_id}/file-events` |

</details>

<details>
<summary>Agents · 5</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listagents"></a>listAgents | GET | `/api/v1/agents` |
| <a id="createagent"></a>createAgent | POST | `/api/v1/agents` |
| <a id="getagent"></a>getAgent | GET | `/api/v1/agents/{agent_id}` |
| <a id="patchagent"></a>patchAgent | PATCH | `/api/v1/agents/{agent_id}` |
| <a id="deleteagent"></a>deleteAgent | DELETE | `/api/v1/agents/{agent_id}` |

</details>

<details>
<summary>Providers · 12</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listproviderintegrations"></a>listProviderIntegrations | GET | `/api/v1/provider-integrations` |
| <a id="getproviderintegration"></a>getProviderIntegration | GET | `/api/v1/provider-integrations/{integration_id}` |
| <a id="listproviders"></a>listProviders | GET | `/api/v1/providers` |
| <a id="createprovider"></a>createProvider | POST | `/api/v1/providers` |
| <a id="getprovider"></a>getProvider | GET | `/api/v1/providers/{provider_id}` |
| <a id="patchprovider"></a>patchProvider | PATCH | `/api/v1/providers/{provider_id}` |
| <a id="deleteprovider"></a>deleteProvider | DELETE | `/api/v1/providers/{provider_id}` |
| <a id="listprovidermodels"></a>listProviderModels | GET | `/api/v1/providers/{provider_id}/models` |
| <a id="discoverprovidermodels"></a>discoverProviderModels | POST | `/api/v1/providers/{provider_id}/models/discover` |
| <a id="testprovider"></a>testProvider | POST | `/api/v1/providers/{provider_id}/tests` |
| <a id="previewproviderscopemigration"></a>previewProviderScopeMigration | POST | `/api/v1/providers/{provider_id}/scope-preview` |
| <a id="migrateproviderscope"></a>migrateProviderScope | POST | `/api/v1/providers/{provider_id}/scope` |

</details>

<details>
<summary>Skills · 7</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listskills"></a>listSkills | GET | `/api/v1/skills` |
| <a id="createskill"></a>createSkill | POST | `/api/v1/skills` |
| <a id="getskill"></a>getSkill | GET | `/api/v1/skills/{skill_id}` |
| <a id="patchskill"></a>patchSkill | PATCH | `/api/v1/skills/{skill_id}` |
| <a id="deleteskill"></a>deleteSkill | DELETE | `/api/v1/skills/{skill_id}` |
| <a id="validateskill"></a>validateSkill | POST | `/api/v1/skills/validations` |
| <a id="planskillimport"></a>planSkillImport | POST | `/api/v1/skills/import-plans` |

</details>

<details>
<summary>MCP · 13</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listmcpservers"></a>listMcpServers | GET | `/api/v1/mcp-servers` |
| <a id="createmcpserver"></a>createMcpServer | POST | `/api/v1/mcp-servers` |
| <a id="getmcpserver"></a>getMcpServer | GET | `/api/v1/mcp-servers/{server_id}` |
| <a id="patchmcpserver"></a>patchMcpServer | PATCH | `/api/v1/mcp-servers/{server_id}` |
| <a id="deletemcpserver"></a>deleteMcpServer | DELETE | `/api/v1/mcp-servers/{server_id}` |
| <a id="listmcpconnections"></a>listMcpConnections | GET | `/api/v1/mcp-servers/{server_id}/connections` |
| <a id="createmcpconnection"></a>createMcpConnection | POST | `/api/v1/mcp-servers/{server_id}/connections` |
| <a id="closemcpconnection"></a>closeMcpConnection | DELETE | `/api/v1/mcp-servers/{server_id}/connections` |
| <a id="listmcptools"></a>listMcpTools | GET | `/api/v1/mcp-servers/{server_id}/tools` |
| <a id="patchmcptool"></a>patchMcpTool | PATCH | `/api/v1/mcp-tools/{tool_id}` |
| <a id="createmcpauthorization"></a>createMcpAuthorization | POST | `/api/v1/mcp-servers/{server_id}/authorizations` |
| <a id="getauthorization"></a>getAuthorization | GET | `/api/v1/authorizations/{authorization_id}` |
| <a id="completeauthorizationcallback"></a>completeAuthorizationCallback | GET | `/api/v1/authorizations/{authorization_id}/callback` |

</details>

<details>
<summary>Workflows · 11</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listworkflows"></a>listWorkflows | GET | `/api/v1/workflows` |
| <a id="createworkflow"></a>createWorkflow | POST | `/api/v1/workflows` |
| <a id="getworkflow"></a>getWorkflow | GET | `/api/v1/workflows/{workflow_id}` |
| <a id="patchworkflow"></a>patchWorkflow | PATCH | `/api/v1/workflows/{workflow_id}` |
| <a id="deleteworkflow"></a>deleteWorkflow | DELETE | `/api/v1/workflows/{workflow_id}` |
| <a id="listworkflowversions"></a>listWorkflowVersions | GET | `/api/v1/workflows/{workflow_id}/versions` |
| <a id="createworkflowversion"></a>createWorkflowVersion | POST | `/api/v1/workflows/{workflow_id}/versions` |
| <a id="getworkflowversion"></a>getWorkflowVersion | GET | `/api/v1/workflows/{workflow_id}/versions/{version_id}` |
| <a id="validateworkflow"></a>validateWorkflow | POST | `/api/v1/workflow-validations` |
| <a id="convertworkflow"></a>convertWorkflow | POST | `/api/v1/workflow-conversions` |
| <a id="runworkflow"></a>runWorkflow | POST | `/api/v1/workflows/{workflow_id}/runs` |

</details>

<details>
<summary>Memories · 10</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listmemories"></a>listMemories | GET | `/api/v1/memories` |
| <a id="creatememory"></a>createMemory | POST | `/api/v1/memories` |
| <a id="getmemory"></a>getMemory | GET | `/api/v1/memories/{memory_id}` |
| <a id="patchmemory"></a>patchMemory | PATCH | `/api/v1/memories/{memory_id}` |
| <a id="deletememory"></a>deleteMemory | DELETE | `/api/v1/memories/{memory_id}` |
| <a id="searchmemories"></a>searchMemories | POST | `/api/v1/memory-search` |
| <a id="listmemoryindexjobs"></a>listMemoryIndexJobs | GET | `/api/v1/memory-index-jobs` |
| <a id="rebuildmemoryindex"></a>rebuildMemoryIndex | POST | `/api/v1/memory-index-jobs` |
| <a id="cancelmemoryindexjob"></a>cancelMemoryIndexJob | POST | `/api/v1/memory-index-jobs/{job_id}/cancel` |
| <a id="listmemoryjobs"></a>listMemoryJobs | GET | `/api/v1/memory-extraction-jobs` |

</details>

<details>
<summary>Credentials · 3</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="createcredential"></a>createCredential | POST | `/api/v1/credentials` |
| <a id="getcredential"></a>getCredential | GET | `/api/v1/credentials/{credential_id}` |
| <a id="deletecredential"></a>deleteCredential | DELETE | `/api/v1/credentials/{credential_id}` |

</details>

<details>
<summary>Plugins · 7</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listplugins"></a>listPlugins | GET | `/api/v1/plugins` |
| <a id="getplugin"></a>getPlugin | GET | `/api/v1/plugins/{plugin_id}` |
| <a id="patchplugin"></a>patchPlugin | PATCH | `/api/v1/plugins/{plugin_id}` |
| <a id="deleteplugin"></a>deletePlugin | DELETE | `/api/v1/plugins/{plugin_id}` |
| <a id="planpluginimport"></a>planPluginImport | POST | `/api/v1/plugins/import-plans` |
| <a id="getinstallationplan"></a>getInstallationPlan | GET | `/api/v1/installation-plans/{plan_id}` |
| <a id="executeinstallationplan"></a>executeInstallationPlan | POST | `/api/v1/installation-plans/{plan_id}/execute` |

</details>

<details>
<summary>Debug · 5</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="getdebugstate"></a>getDebugState | GET | `/api/v1/runs/{run_id}/debug/state` |
| <a id="getbreakpoints"></a>getBreakpoints | GET | `/api/v1/runs/{run_id}/debug/breakpoints` |
| <a id="setbreakpoints"></a>setBreakpoints | PUT | `/api/v1/runs/{run_id}/debug/breakpoints` |
| <a id="stepworkflow"></a>stepWorkflow | POST | `/api/v1/runs/{run_id}/debug/step` |
| <a id="updatedebugstate"></a>updateDebugState | POST | `/api/v1/runs/{run_id}/debug/updates` |

</details>

<details>
<summary>Context · 6</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="getsessioncontextwindow"></a>getSessionContextWindow | GET | `/api/v1/sessions/{session_id}/context/window` |
| <a id="getsessioncontext"></a>getSessionContext | GET | `/api/v1/sessions/{session_id}/context` |
| <a id="getinvocationcontext"></a>getInvocationContext | GET | `/api/v1/invocations/{invocation_id}/context` |
| <a id="compresscontext"></a>compressContext | POST | `/api/v1/sessions/{session_id}/context/compressions` |
| <a id="clearcontext"></a>clearContext | POST | `/api/v1/sessions/{session_id}/context/clear` |
| <a id="listsessioncontexts"></a>listSessionContexts | GET | `/api/v1/sessions/{session_id}/contexts` |

</details>

<details>
<summary>Commands · 3</summary>

| Operation | Method | Path |
|---|---|---|
| <a id="listcommands"></a>listCommands | GET | `/api/v1/commands` |
| <a id="executecommand"></a>executeCommand | POST | `/api/v1/commands/execute` |
| <a id="getcatalog"></a>getCatalog | GET | `/api/v1/catalogs/{kind}` |

</details>
