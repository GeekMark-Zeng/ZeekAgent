import type { OperationId } from "../../client-sdk/generated/operation-types";
import type { ServiceEvent } from "../../client-sdk/protocol";
import { mergePositions, noticePosition } from "./event-position";
import { runOperationQueries, workspaceIntakeQueries, type CoreApi, type RefreshScope } from "../api";

const modelAttempts: Partial<Record<string, readonly OperationId[]>> = {
  "attempt.started": ["listAttempts", "getRunOutputRate"],
  "attempt.finished": ["listAttempts", "getRunOutputRate", "getRun", "listInvocations", "getInvocation"],
};

const operations: Record<string, readonly OperationId[]> = {
  "attempt.started": ["listAttempts"],
  "attempt.finished": ["listAttempts"],
  "run.recovery.changed": runOperationQueries,
  "hyper.dispatch.changed": ["listHyperTasks", "getHyperTask", "getHyperLatestProgressReport"],
  "hyper.context.recorded": ["getHyperObjectiveContext"],
  "hyper.notification.published": ["listHyperNotifications", "listHyperConversations", "getHyperConversation"],
  "hyper.notification.changed": [
    "listHyperNotifications", "getHyperReportReview", "listHyperConversations", "getHyperConversation",
  ],
  "hyper.objective.changed": [
    "getHyperLatestProgressReport",
    "getHyperRestoreReview",
    "listHyperMemories", "getHyperMemory",
    "getHyperObjectiveContext", "listHyperContextSources",
    "listHyperObjectives",
    "getHyperObjective",
    "listHyperObjectiveInputs",
    "listHyperTargetResolutions",
    "listHyperRequirements",
    "listHyperDeliveryOutcomes",
    "listHyperTasks",
    "getHyperTask",
    "listHyperTaskDependencies",
    "listHyperJointAttempts",
    "listHyperTaskInstructions",
    "listHyperTaskReports", "getHyperReportReview", "listHyperConversationInputs", "listHyperConversationTurns",
    "listHyperNotifications",
    "listHyperNotificationSources",
    "listHyperWorkspaceActivity",
    "getHyperWorkspaceProfile",
  ],
  "hyper.input.changed": ["getHyperObjectiveContext", "listHyperContextSources", "getHyperObjective",
    "listHyperObjectives", "listHyperConversations", "getHyperConversation",
    "listHyperObjectiveInputs", "listHyperConversationInputs", "listHyperConversationTurns", "getHyperReportReview"],
  "hyper.task.changed": [
    "getHyperLatestProgressReport", "getHyperObjective",
    "listHyperMemories", "getHyperMemory",
    "listHyperContextSources",
    "listHyperTasks", "getHyperTask", "listHyperRequirements", "listHyperDeliveryOutcomes",
    "listHyperJointAttempts", "listHyperTaskInstructions",
    "listHyperTaskReports", "getHyperReportReview", "listHyperObjectiveInputs",
  ],
  "run.created": [
    "getRun",
    "getSession",
    "listSessions",
    "listHyperAgents",
    "listTurns",
    "listTurnRuns",
  ],
  "run.status": [
    "getRun",
    "getSession",
    "listSessions",
    "listHyperAgents",
    "getSessionContextWindow",
  ],
  "run.finished": [
    "getRun",
    "listCheckpoints",
    "getSession",
    "listSessions",
    "listHyperAgents",
    "listTurnRuns",
    "listRunOperations",
    "listRunUnknownOperations",
    "getRunUnknownOperation",
    "listRunArtifacts",
    "getSessionContext",
    "getSessionContextWindow",
    "getInvocationContext",
    "listAgentTasks",
    "listInvocations",
  ],
  "message.completed": ["listMessages", "getSessionContextWindow"],
  "message.failed": ["listMessages"],
  "tool.execution": ["listRunOperations", "listRunUnknownOperations", "getRunUnknownOperation"],
  "subagent.event": [
    "listInvocations",
    "getInvocationContext",
    "listAgentTasks",
    "listAgentTaskMessages",
  ],
  "workflow.node": ["getRun"],
  "phase.change": ["getRun"],
  "approval.request": ["listApprovals"],
  "approval.resolved": ["listApprovals", "getRun"],
  "input.request": ["listRunQuestions"],
  "input.accepted": ["listRunInputs"],
  "input.applied": ["listRunInputs", "getRun"],
  "checkpoint.confirmed": ["getRun", "listCheckpoints"],
  "recovery.required": [
    "getRun",
    "listCheckpoints",
    "listRunOperations",
    "listRunUnknownOperations",
    "getRunUnknownOperation",
    "listAgentTasks",
    "listInvocations",
  ],
  "token.usage": [],
  "context.changed": [
    "listSessionContexts",
    "getSessionContext",
    "getSessionContextWindow",
    "getInvocationContext",
  ],
  "context.compressed": ["getSessionContext", "getSessionContextWindow"],
  "memory.changed": ["listMemories"],
  "changeset.changed": ["listChangeSets"],
  "artifact.created": ["listRunArtifacts"],
  "process.status": ["listRunProcesses", "listRunUnknownOperations"],
  "process.output": [],
};

export class EventRefresh {
  private changedSessions = new Set<string>();
  private changedRuns = new Set<string>();
  private states = new Map<string, string>();
  private pending = new Map<
    string,
    { operation?: OperationId; scope?: RefreshScope }
  >();
  private publications = new Set<string>();
  private publicationTimer: ReturnType<typeof setTimeout> | undefined;
  private replayNotices = new Set<string>();
  private replayTimer: ReturnType<typeof setTimeout> | undefined;
  private timer: ReturnType<typeof setTimeout> | undefined;
  constructor(private readonly api: CoreApi) {}
  accept(event: ServiceEvent) {
    this.api.sessionActivity.accept(event);
    const resolution = event.type === "run.recovery.changed";
    if (resolution && (!event.run_id || typeof event.payload.operation_id !== "string")) return;
    if (event.type.endsWith(".delta")) return;
    if (event.type === "job.status") {
      this.queueJob(event);
      this.schedule();
      return;
    }
    if (event.type === "hyper.conversation.changed") {
      this.queueConversation(event.payload);
      this.schedule();
      return;
    }
    if (event.type === "files.changed") {
      if (event.session_id) this.changedSessions.add(event.session_id);
      if (event.run_id) this.changedRuns.add(event.run_id);
      this.schedule();
      return;
    }
    if (event.type === "run.status" && event.run_id) {
      const state = `${event.payload.status}:${event.payload.awaiting_children === true}`;
      if (this.states.get(event.run_id) === state) return;
      this.states.set(event.run_id, state);
    }
    if (event.type === "run.finished" && event.run_id)
      this.states.delete(event.run_id);
    if (this.states.size > 500)
      this.states.delete(this.states.keys().next().value!);
    if (
      event.type === "run.status" || event.type === "run.created" || event.type === "run.finished" ||
      event.type === "hyper.dispatch.changed" || event.type === "hyper.objective.changed" ||
      event.type === "process.status" || event.type === "recovery.required" ||
      (event.type === "subagent.event" && event.payload.action !== "message_delivered") ||
      (event.type === "tool.execution" && event.run_id && !this.states.get(event.run_id)?.startsWith("running:"))
    ) this.pending.set("getHyperAgent", { operation: "getHyperAgent" });
    const resultWorkspace =
      event.type === "hyper.task.changed" && typeof event.payload.workspace_id === "string"
        ? event.payload.workspace_id : undefined;
    if (resultWorkspace) {
      this.pending.set(JSON.stringify(["workspace-result", resultWorkspace]), {
        operation: "listHyperWorkspaceActivity", scope: { workspace_id: resultWorkspace },
      });
    }
    const profileChange = event.type === "configuration.changed" && event.payload.resource_kind === "workspace_profile";
    const profileBatch = event.type === "configuration.changed" && event.payload.resource_kind === "workspace_profile_checks";
    const profileWorkspaces = profileBatch && Array.isArray(event.payload.workspace_ids)
      ? event.payload.workspace_ids : [profileChange ? event.payload.resource_id : resultWorkspace];
    for (const profileWorkspace of profileWorkspaces) {
      if (typeof profileWorkspace !== "string") continue;
      this.pending.set(JSON.stringify(["workspace-profile", profileWorkspace]), {
        operation: "getHyperWorkspaceProfile", scope: { workspace_id: profileWorkspace },
      });
    }
    if (resultWorkspace || event.type === "hyper.objective.changed") {
      this.pending.set("workspace-result-search", {
        operation: "listHyperWorkspaces", scope: { directorySearch: true },
      });
    }
    const intake = event.type === "configuration.changed" && event.payload.resource_kind === "hyper_workspace_policy";
    if (intake && typeof event.payload.resource_id === "string") {
      const workspace_id = event.payload.resource_id;
      for (const operation of workspaceIntakeQueries)
        this.pending.set(JSON.stringify([operation, workspace_id]), { operation, scope: { workspace_id } });
    }
    const coordinationMemory = event.type === "memory.changed" && event.payload.namespace === "coordination";
    const createdSession = event.type === "configuration.changed" && event.payload.resource_kind === "session" &&
      event.payload.version === 1 && event.payload.resource_id === event.session_id ? event.session_id : undefined;
    if (createdSession) {
      const sessions = this.pending.get("created-sessions")?.scope?.createdSessions;
      if (sessions) sessions.add(createdSession);
      else this.pending.set("created-sessions", { scope: { createdSessions: new Set([createdSession]) } });
    }
    const reminders = event.type === "configuration.changed" && event.payload.resource_kind === "hyper_notification_preferences";
    if (reminders) {
      this.pending.set("getHyperNotificationPreferences", { operation: "getHyperNotificationPreferences" });
      this.pending.set("reminder-count", { operation: "listHyperNotifications", scope: { reminderCounts: true } });
    }
    const attemptUpdates = event.payload.kind === "model" ? modelAttempts[event.type] : undefined;
    if ((reminders && event.payload.progress_visibility_changed === true) ||
      (event.type === "hyper.objective.changed" && typeof event.payload.plan_available === "boolean") ||
      (event.type === "hyper.task.changed" && event.payload.conversation_message === true)) {
      this.pending.set("listHyperConversations", { operation: "listHyperConversations" });
      this.pending.set("getHyperConversation", { operation: "getHyperConversation" });
    }
    const selected = coordinationMemory
      ? (["listHyperMemories", "getHyperMemory", "listHyperContextSources"] as const)
      : event.type === "configuration.changed" &&
      event.payload.resource_kind === "hyperagent"
        ? ["getHyperAgent" as const]
        : reminders || intake || profileChange || profileBatch || createdSession
          ? [] : attemptUpdates ?? operations[event.type];
    if (selected) {
      for (const operation of selected) {
        if (coordinationMemory && typeof event.payload.memory_id === "string") {
          const memory_id = event.payload.memory_id;
          const key = operation === "listHyperMemories" ? operation : JSON.stringify([operation, memory_id]);
          this.pending.set(key, { operation, scope: { memory_id } });
          continue;
        }
        // Neither inventory accepts run_id or session_id. One refresh covers all visible filters.
        if (
          operation === "getHyperAgent" || operation === "listSessions" ||
          operation === "listHyperAgents" || operation === "listHyperConversations" ||
          operation === "getHyperConversation" ||
          operation === "listHyperObjectives"
        ) {
          this.pending.set(operation, { operation });
        } else if (operation === "getInvocation" && event.invocation_id) {
          const invocation_id = event.invocation_id;
          this.pending.set(JSON.stringify([operation, invocation_id]), { operation, scope: { invocation_id } });
        } else if (
          typeof event.payload.objective_id === "string" &&
          event.type.startsWith("hyper.")
        ) {
          const objective_id = event.payload.objective_id;
          const task_id =
            (operation === "getHyperTask" || operation === "listHyperJointAttempts" ||
              operation === "listHyperTaskInstructions" || operation === "listHyperTaskReports" ||
              operation === "listHyperObjectiveInputs" || operation === "getHyperReportReview" ||
              operation === "listHyperMemories" || operation === "getHyperMemory") &&
            typeof event.payload.task_id === "string"
              ? event.payload.task_id
              : undefined;
          const key = JSON.stringify([operation, objective_id, task_id]);
          if (operation === "listHyperNotifications") {
            this.scheduleNotices(event.type, key);
            const pending = this.pending.get(key);
            const position = noticePosition(event);
            const eventPosition = pending ? mergePositions(pending.scope?.eventPosition, position) : position;
            this.pending.set(key, { operation, scope: { objective_id, eventPosition } });
            continue;
          }
          if (event.type === "hyper.context.recorded" && typeof event.payload.decision_id === "string") {
            const pending = this.pending.get(key);
            if (pending) pending.scope?.contextDecisions?.add(event.payload.decision_id);
            else this.pending.set(key, { operation, scope: {
              objective_id, contextDecisions: new Set([event.payload.decision_id]),
            } });
          } else {
            this.pending.set(key, { operation, scope: task_id ? { objective_id, task_id } : { objective_id } });
          }
        } else {
          const key = `${operation}:${event.run_id || ""}:${event.session_id || ""}`;
          if (resolution && (operation === "getOperation" || operation === "getRunUnknownOperation")) {
            const operation_id = String(event.payload.operation_id);
            this.pending.set(JSON.stringify([key, operation_id]), { operation, scope: {
              run_id: event.run_id, session_id: event.session_id, operation_id,
            } });
          } else this.pending.set(key, { operation, scope: event });
        }
      }
    } else this.pending.set("all", {});
    if (this.pending.size) this.schedule();
  }
  private schedule() {
    // A fixed window cannot be postponed indefinitely by a burst of events.
    if (!this.timer) this.timer = setTimeout(() => this.flush(), 250);
  }
  private queueJob({ payload, session_id }: ServiceEvent) {
    const job_id = typeof payload.job_id === "string" ? payload.job_id : undefined;
    this.pending.set(JSON.stringify(["getJob", job_id]), { operation: "getJob", scope: { job_id } });
    const copy_id = typeof payload.working_copy_id === "string" ? payload.working_copy_id : undefined;
    if (copy_id) {
      this.pending.set(JSON.stringify(["getWorkingCopy", copy_id]), {
        operation: "getWorkingCopy", scope: { copy_id },
      });
    }
    // A copy is bound when the session is created. Preparing its baseline changes
    // only the copy. Forks and legacy jobs can still change the session inventory.
    if (payload.kind !== "working_copy" || !copy_id) {
      this.pending.set("listSessions", { operation: "listSessions" });
      this.pending.set(JSON.stringify(["getSession", session_id]), { operation: "getSession", scope: { session_id } });
    }
    if (session_id && payload.status === "succeeded") {
      this.pending.set("listHyperAgents", { operation: "listHyperAgents" });
    }
  }
  private queueConversation(payload: ServiceEvent["payload"]) {
    const { conversation_id } = payload;
    // Retirement also changes task ownership and visibility outside the conversation.
    if (typeof conversation_id !== "string" || !conversation_id || payload.deleted === true) {
      this.pending.set("all", {});
      return;
    }
    this.pending.set("listHyperConversations", { operation: "listHyperConversations" });
    const read = payload.messages_read === true;
    if (read) {
      this.pending.set("reminder-count", { operation: "listHyperNotifications", scope: { reminderCounts: true } });
    }
    const changed = read ? ["getHyperConversation"] as const :
      ["getHyperConversation", "listHyperConversationTurns", "listHyperConversationInputs"] as const;
    for (const operation of changed) {
      this.pending.set(JSON.stringify([operation, conversation_id]), { operation, scope: { conversation_id } });
    }
  }
  private scheduleNotices(type: string, key: string) {
    if (type === "hyper.notification.published") {
      this.publications.add(key);
      this.publicationTimer ??= setTimeout(() => {
        this.publicationTimer = undefined;
        this.flushNotices(this.publications);
      }, 32);
    } else if (type === "hyper.notification.changed" && this.pending.has(key)) {
      // The current list can already contain a new approval whose publication is
      // behind older events. Keep one early read per ordinary window, even after
      // it fires. Later changes still get the normal reconciliation at 250 ms.
      this.replayNotices.add(key);
      this.replayTimer ??= setTimeout(() => this.flushNotices(this.replayNotices, true), 100);
    }
  }
  private flushNotices(keys: Set<string>, lookAhead = false) {
    const refreshed = new Set<string>();
    for (const key of keys) {
      const query = this.pending.get(key);
      if (!query) continue;
      this.pending.delete(key);
      // An old snapshot can cover every event seen so far and still miss a new
      // approval at the tail. Only the bounded look-ahead bypasses that boundary.
      const scope = lookAhead ? { objective_id: query.scope?.objective_id } : query.scope;
      this.api.refresh(query.operation, scope, refreshed);
    }
    keys.clear();
  }
  private cancelPublications() {
    clearTimeout(this.publicationTimer);
    this.publicationTimer = undefined;
    this.publications.clear();
    clearTimeout(this.replayTimer);
    this.replayTimer = undefined;
    this.replayNotices.clear();
  }
  private flush() {
    this.timer = undefined;
    this.cancelPublications();
    for (const sessionId of this.changedSessions)
      this.api.invalidate("getSessionFileChanges", {
        path: { session_id: sessionId },
        query: { limit: 200 },
      });
    this.changedSessions.clear();
    for (const runId of this.changedRuns)
      this.api.invalidate("getRunChanges", {
        path: { run_id: runId },
        query: { limit: 200 },
      });
    this.changedRuns.clear();
    const pending = [...this.pending.values()];
    this.pending.clear();
    if (pending.some((item) => !item.operation && !item.scope)) this.api.refresh();
    else {
      const refreshed = new Set<string>();
      for (const { operation, scope } of pending)
        this.api.refresh(operation, scope, refreshed);
    }
  }
  dispose() {
    clearTimeout(this.timer);
    this.timer = undefined;
    this.cancelPublications();
    this.pending.clear();
    this.changedSessions.clear();
    this.changedRuns.clear();
    this.states.clear();
  }
}
