import { nextDirectoryPage, type DirectoryOperation } from "./workspaces/directory-page";
import type { Request, RequestOptions } from "../client-sdk/transport";
import { ServiceError, type ServiceResponse, type ServiceEvent } from "../client-sdk/protocol";
import type { OperationId } from "../client-sdk/generated/operation-types";
import type { EventPosition } from "../client-sdk/generated/models/EventPosition";
import { coversPosition, mergePositions } from "./events/event-position";
import operations from "../client-sdk/generated/operations.json";
import {
  record,
  records,
  stableKey,
  text,
  number,
  type RecordValue,
} from "./records";
import { JobRegistry } from "./job-registry";
import { SessionActivityRegistry } from "./conversation/session-activity";
import {
  firstPage,
  interruptedConnection,
  resourceUnavailable,
  snapshotExpired,
} from "./resource-errors";

export type RefreshScope = Pick<ServiceEvent, "run_id" | "session_id" | "invocation_id"> & {
  job_id?: string;
  copy_id?: string;
  operation_id?: string;
  objective_id?: string;
  task_id?: string;
  workspace_id?: string;
  conversation_id?: string;
  directorySearch?: boolean;
  reminderCounts?: boolean;
  contextDecisions?: Set<string>;
  memory_id?: string;
  createdSessions?: Set<string>;
  eventPosition?: EventPosition;
};

export const runOperationQueries = [
  "getRun", "listRunOperations", "listRunUnknownOperations", "getRunUnknownOperation", "getOperation",
] as const;
export const workspaceIntakeQueries = ["getHyperWorkspacePolicy", "listHyperTasks", "getHyperTask", "getHyperObjectiveProgress"] as const;

export interface QueryState {
  data?: unknown;
  response?: ServiceResponse;
  error?: Error;
  loading: boolean;
  loaded: boolean;
}
const empty: QueryState = { loading: false, loaded: false };

const unchangedBySessionCreation = new Set<OperationId>([
  "listProviders", "listWorkspaces", "getWorkspaceAvailability", "getHyperNotificationPreferences",
]);
const sessionOwnedRecords = new Set<OperationId>(["getRun", "getMessage", "getWorkingCopy"]);

function affectedBySessionCreation(
  operation: OperationId, options: RequestOptions, state: QueryState | undefined, sessions: Set<string>,
) {
  // Forking adds a child to an already open parent's tree.
  if (operation === "getSessionTree") return true;
  if (unchangedBySessionCreation.has(operation)) return false;
  const owner = text(options.path?.session_id || options.query?.session_id ||
    (sessionOwnedRecords.has(operation) ? record(state?.data).session_id : undefined));
  return !owner || sessions.has(owner);
}

function showsReportFrom(operation: OperationId, state: QueryState | undefined, taskId: string) {
  if (operation !== "getHyperReportReview" && operation !== "listHyperObjectiveInputs") return true;
  if (state?.loading) return true;
  const data = record(state?.data);
  const reviews = operation === "getHyperReportReview" ? [data] : records(data.items).map(row => record(row.inquiry));
  return reviews.some(review => records(review.sources).some(source => source.task_id === taskId));
}

function profileCitesObjective(state: QueryState | undefined, goal: string) {
  if (state?.loading) return true;
  const profile = record(state?.data);
  return record(profile.verified_source).objective_id === goal ||
    records(profile.suggestions).some(row => record(row.source).objective_id === goal);
}

function memoryCitesReport(state: QueryState | undefined, goal: string, task?: string) {
  if (state?.loading) return true;
  const data = record(state?.data);
  const rows = Array.isArray(data.items) ? records(data.items) : [data];
  return rows.some(row => {
    const basis = record(row.basis);
    const report = record(basis.report);
    return basis.objective_id === goal && !!report.id && (!task || report.task_id === task);
  });
}

export class CoreApi {
  constructor(readonly request: Request) {}

  readonly jobs = new JobRegistry();
  readonly sessionActivity = new SessionActivityRegistry();
  private listedRunReads = new Map<string, { runId: string }>();
  private observeActivity(operation: OperationId, value: unknown) {
    if (operation === "getRun") this.sessionActivity.observe(record(value));
    if (operation === "listSessions")
      for (const row of records(record(value).items))
        void this.reconcileListedRun(row).catch(() => {});
  }
  private async reconcileListedRun(row: RecordValue) {
    const sessionId = text(row.id);
    if (!sessionId || row.deleted_at) return;
    const active = text(row.active_run_id);
    const pending = this.listedRunReads.get(sessionId);
    if (!active) {
      const lastRun = pending?.runId || this.sessionActivity.pendingRun(sessionId);
      // An inventory that no longer lists the Run may be newer than its in-flight status read.
      if (lastRun) await this.read("getRun", { path: { run_id: lastRun } }, true);
      return;
    }
    if (pending?.runId === active || this.sessionActivity.hasLiveRun(sessionId, active)) return;
    const probe = { runId: active };
    this.listedRunReads.set(sessionId, probe);
    try {
      await this.readFresh("getRun", { path: { run_id: active } });
    } finally {
      if (this.listedRunReads.get(sessionId) === probe) this.listedRunReads.delete(sessionId);
    }
  }
  async observeJobEvent(value: unknown) {
    const row = record(value);
    const id = text(row.job_id);
    if (!id) return;
    const epoch = this.epoch;
    // Legacy events omit the job kind. Resolve it before exposing background work.
    if (text(row.kind) && Number.isSafeInteger(row.attempts) && Number.isSafeInteger(row.version)) {
      this.jobs.observe(row);
      return;
    }
    if (!this.jobs.knowsKind(id)) {
      let job: unknown;
      try {
        job = await this.read("getJob", { path: { job_id: id } });
      } catch (error) {
        if (epoch !== this.epoch) return;
        throw error;
      }
      if (epoch !== this.epoch) return;
      this.jobs.observe(job);
    }
    this.jobs.observe(row);
  }
  private cache = new Map<string, QueryState>();
  private listeners = new Set<() => void>();
  private queryListeners = new Map<string, Set<() => void>>();
  private pending = new Map<string, Promise<unknown>>();
  private revisions = new Map<string, number>();
  private dirty = new Map<string, EventPosition | undefined>();
  private epoch = 0;
  get connectionGeneration() {
    return this.epoch;
  }
  private inventoryRevision = 0;
  private sessionStarts = new Map<string, RecordValue>();
  sessionStart = (id: string) => this.sessionStarts.get(id);
  acceptSessionStart(value: unknown) {
    const started = record(value);
    const session = record(started.session);
    if (!text(session.id) || !text(record(started.run).run_id))
      throw new Error(
        "CoreService did not return the new session and first run.",
      );
    this.sessionStarts.set(text(session.id), started);
    if (started.title_job_id)
      this.jobs.observe({ job_id: started.title_job_id, status: "queued" });
    const options = { path: { session_id: text(session.id) } };
    const cached = record(this.snapshot(this.key("getSession", options)).data);
    const current =
      number(cached.version) >= number(session.version) && cached.id
        ? cached
        : session;
    this.set("getSession", options, current);
    // An idempotent replay is the original acceptance snapshot, not the latest session.
    void this.read("getSession", options, true).catch(() => {});
    return current;
  }
  private queries = new Map<
    string,
    { operation: OperationId; options: RequestOptions; count: number }
  >();
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  subscribeQuery(key: string, listener: () => void) {
    const listeners = this.queryListeners.get(key) ?? new Set<() => void>();
    listeners.add(listener);
    this.queryListeners.set(key, listeners);
    return () => {
      listeners.delete(listener);
      if (!listeners.size && this.queryListeners.get(key) === listeners) {
        this.queryListeners.delete(key);
        if (key.startsWith("getMessage:")) this.evictKey(key);
      }
    };
  }
  // The bridge sends omitted parameter maps as empty objects.
  key = (
    operation: OperationId,
    { path = {}, query = {}, headers = {}, ...options }: RequestOptions = {},
  ) => `${operation}:${stableKey([path, query, headers, options])}`;
  snapshot = (key: string) => this.cache.get(key) || empty;
  watch(operation: OperationId, options: RequestOptions = {}) {
    const key = this.key(operation, options);
    const epoch = this.epoch;
    this.queries.set(key, {
      operation,
      options,
      count: (this.queries.get(key)?.count || 0) + 1,
    });
    return () => {
      if (epoch !== this.epoch) return;
      const query = this.queries.get(key);
      if (!query || query.count <= 1) {
        this.queries.delete(key);
        // Questions, grants and replay eligibility can change while a view is
        // hidden. After the last watcher leaves it misses scoped invalidations.
        if (operation === "getHyperTask" || operation === "listCheckpoints" ||
          operation === "getHyperNotificationPreferences" || operation === "getHyperLatestProgressReport" ||
          operation === "listHyperTaskReports" || operation === "getHyperReportReview" ||
          operation === "listHyperContextSources" || operation === "listHyperContextInputPassages" ||
          operation === "getHyperMemory" || operation === "getMessage" ||
          (operation === "listHyperObjectiveInputs" && options.query?.input_revision !== undefined)) {
          this.evict(operation, options);
        }
      } else query.count--;
    };
  }
  private publish(key: string, state: QueryState) {
    this.cache.set(key, state);
    this.notify(key);
  }
  private notify(key: string) {
    this.queryListeners.get(key)?.forEach(listener => listener());
    for (const listener of this.listeners) listener();
  }
  invalidate(operation: OperationId, options: RequestOptions = {}) {
    const key = this.key(operation, options);
    const state = this.cache.get(key);
    if (!state) return;
    if (this.queries.has(key) || this.pending.has(key)) {
      void this.read(operation, options, true).catch(() => {});
    } else this.publish(key, { ...state, loaded: false, error: undefined });
  }
  invalidateOperation(operation: OperationId) {
    for (const [key, state] of this.cache) {
      if (!key.startsWith(`${operation}:`)) continue;
      const query = this.queries.get(key);
      if (query) this.invalidate(operation, query.options);
      else {
        this.revisions.set(key, (this.revisions.get(key) || 0) + 1);
        if (this.pending.has(key)) this.dirty.set(key, undefined);
        this.publish(key, { ...state, loaded: false, error: undefined });
      }
    }
  }
  evict(operation: OperationId, options: RequestOptions = {}) {
    this.evictKey(this.key(operation, options));
  }
  private evictKey(key: string) {
    if (this.queries.has(key)) return;
    // Expanded reasoning can subscribe to a message without continuously watching it.
    // Release the body and detach pending responses only after both consumers leave.
    if (key.startsWith("getMessage:") && this.queryListeners.has(key)) return;
    const changed = this.cache.delete(key);
    this.dirty.delete(key);
    this.pending.delete(key);
    this.revisions.delete(key);
    if (changed) this.notify(key);
  }
  evictAfterRead(operation: OperationId, options: RequestOptions) {
    const key = this.key(operation, options);
    const epoch = this.epoch;
    const release = () => {
      if (this.epoch !== epoch || this.queries.has(key)) return;
      const pending = this.pending.get(key);
      if (pending) void pending.then(release, release);
      else this.evict(operation, options);
    };
    release();
  }
  clear() {
    this.sessionActivity.resetStream();
    this.epoch++;
    this.queries.clear();
    this.clearResources();
  }
  private clearResources() {
    this.listedRunReads.clear();
    this.sessionStarts.clear();
    this.cache.clear();
    this.pending.clear();
    this.revisions.clear();
    this.dirty.clear();
    for (const listeners of this.queryListeners.values())
      for (const listener of listeners) listener();
    for (const listener of this.listeners) listener();
  }
  // Independent observers want the current probe. Only an invalidation needs a trailing read.
  readFresh(operation: OperationId, options: RequestOptions = {}) {
    return (
      this.pending.get(this.key(operation, options)) ??
      this.read(operation, options, true)
    );
  }
  async read(
    operation: OperationId,
    options: RequestOptions = {},
    force = false,
  ): Promise<unknown> {
    const key = this.key(operation, options);
    const existing = this.cache.get(key);
    if (!force && existing?.loaded && !existing.error) return existing.data;
    if (this.pending.has(key)) {
      if (force) this.dirty.set(key, undefined);
      return this.pending.get(key)!;
    }
    const epoch = this.epoch;
    const inventory = this.inventoryRevision;
    const revision = this.revisions.get(key) || 0;
    let readResponse = this.request(operation, options);
    // Probe a briefly interrupted authority read once, shared by every current subscriber.
    if (operation === "getHyperAgent") {
      readResponse = readResponse.catch((error: unknown) => {
        if (!interruptedConnection(error) || record(error.detail.details).timeout ||
          epoch !== this.epoch || this.pending.get(key) !== promise || !this.queries.has(key) ||
          revision !== (this.revisions.get(key) || 0) || options.signal?.aborted) throw error;
        this.publish(key, { ...existing, loaded: existing?.loaded ?? false, loading: true, error });
        return this.request(operation, options);
      });
    }
    const promise: Promise<unknown> = readResponse
      .then((response) => {
        if (epoch !== this.epoch)
          throw new Error(
            "The service connection changed while reading this resource.",
          );
        if (inventory !== this.inventoryRevision)
          throw new Error("The resource list changed. Refresh and try again.");
        if (this.pending.get(key) !== promise) return response.data;
        this.jobs.observe(response.data);
        if (revision === (this.revisions.get(key) || 0)) {
          this.observeActivity(operation, response.data);
          this.publish(key, {
            data: response.data,
            response,
            loaded: true,
            loading: false,
          });
        }
        return response.data;
      })
      .catch((error) => {
        if (
          this.pending.get(key) === promise &&
          revision === (this.revisions.get(key) || 0)
        ) {
          const invalidSource = (operation === "getHyperAgent" && !interruptedConnection(error)) ||
            (operation === "getRunUnknownOperation" &&
              error instanceof ServiceError &&
              (error.detail.status === 403 || error.detail.status === 409));
          this.publish(key, {
            ...(invalidSource || resourceUnavailable(error) ? {} : existing),
            loaded: true,
            loading: false,
            error: error instanceof Error ? error : new Error(String(error)),
          });
        }
        throw error;
      })
      .finally(() => {
        if (this.pending.get(key) === promise) {
          this.pending.delete(key);
          if (!this.cache.has(key) && !this.queries.has(key))
            this.revisions.delete(key);
          const target = this.dirty.get(key);
          if (this.dirty.delete(key) && !this.coversEvent(key, target))
            void this.read(operation, options, true).catch(() => {});
        }
      });
    this.pending.set(key, promise);
    this.publish(key, {
      ...existing,
      loaded: existing?.loaded ?? false,
      loading: true,
      error: operation === "getHyperAgent" ? existing?.error : undefined,
    });
    return promise;
  }
  set(operation: OperationId, options: RequestOptions, data: unknown) {
    const key = this.key(operation, options);
    this.revisions.set(key, (this.revisions.get(key) || 0) + 1);
    if (operation === "getRun") this.sessionActivity.observe(record(data));
    this.publish(key, {
      data,
      loaded: true,
      loading: false,
    });
  }
  private coversEvent(key: string, target?: EventPosition) {
    if (!target) return false;
    const snapshot = this.cache.get(key);
    return snapshot?.loaded && !snapshot.error && coversPosition(snapshot.data, target);
  }
  refresh(operation?: OperationId, scope?: RefreshScope, refreshed?: Set<string>) {
    for (const [key, query] of this.queries)
      if (
        !refreshed?.has(key) &&
        (operation ||
          ![
            "getWorkspaceGitChanges",
            "getWorkspaceGitDiff",
            "getSessionFileChanges",
            "getRunChanges",
            "getRunChangeDiff",
            "getHyperObjectiveProgress",
          ].includes(query.operation)) &&
        (!operation || query.operation === operation) &&
        (!scope?.createdSessions || affectedBySessionCreation(
          query.operation, query.options, this.cache.get(key), scope.createdSessions,
        )) &&
        (query.operation !== "getInvocation" || !scope?.invocation_id ||
          query.options.path?.invocation_id === scope.invocation_id) &&
        (!scope?.reminderCounts || query.options.query?.include_reminder_count === true) &&
        (!scope?.directorySearch || !!query.options.query?.query) &&
        (!scope?.workspace_id || query.operation !== "getHyperTask" ||
          !record(this.cache.get(key)?.data).workspace_id ||
          record(this.cache.get(key)?.data).workspace_id === scope.workspace_id) &&
        (!scope?.objective_id || (query.operation !== "getHyperMemory" && query.operation !== "listHyperMemories") ||
          memoryCitesReport(this.cache.get(key), scope.objective_id, scope.task_id)) &&
        (!scope?.memory_id || (
          (query.operation !== "getHyperMemory" || query.options.path?.memory_id === scope.memory_id) &&
          (query.operation !== "listHyperContextSources" || this.cache.get(key)?.loading ||
            records(record(this.cache.get(key)?.data).items).some(source =>
              source.kind === "memory" && source.resource_id === scope.memory_id)))) &&
        (!scope?.contextDecisions || (!query.options.query?.cursor &&
          (!query.options.query?.decision_id || scope.contextDecisions.has(text(query.options.query.decision_id))))) &&
        (query.operation !== "getHyperWorkspaceProfile" || !scope?.objective_id || !!scope.workspace_id ||
          profileCitesObjective(this.cache.get(key), scope.objective_id)) &&
        (query.operation !== "listHyperConversationTurns" || !scope?.objective_id ||
          (query.options.query?.include_receipts === true &&
            (this.cache.get(key)?.loading || records(record(this.cache.get(key)?.data).items)
              .some(turn => turn.objective_id === scope.objective_id && !!turn.input_id)))) &&
        (query.operation !== "listHyperWorkspaceActivity" ||
          !scope?.objective_id || !!scope.workspace_id || this.cache.get(key)?.loading ||
          records(record(this.cache.get(key)?.data).items).some(result => result.objective_id === scope.objective_id)) &&
        (!scope?.task_id || showsReportFrom(query.operation, this.cache.get(key), scope.task_id)) &&
        (!scope ||
          ([
            "run_id", "session_id", "objective_id", "task_id", "workspace_id",
            "operation_id", "conversation_id", "job_id", "copy_id",
          ] as const).every((key) => {
            const queried =
              query.options.path?.[key] || query.options.query?.[key];
            return !queried || !scope[key] || queried === scope[key];
          }))
      ) {
        const position = scope?.eventPosition;
        if (position) {
          // A response may already cover later parts of a durable replay. Check
          // every affected objective before deciding whether this key needs a read.
          if (this.coversEvent(key, position)) continue;
          if (this.pending.has(key)) {
            const required = this.dirty.has(key) ? mergePositions(this.dirty.get(key), position) : position;
            this.dirty.set(key, required);
            continue;
          }
        }
        refreshed?.add(key);
        void this.read(query.operation, query.options, true).catch(() => {});
      }
  }
  async mutate(operation: OperationId, options: RequestOptions = {}) {
    const epoch = this.epoch;
    const response = await this.request(operation, options);
    if (epoch !== this.epoch)
      throw new Error(
        "The service connection changed. Check the previous service for this operation's result before retrying.",
      );
    this.jobs.observe(
      operation === "deleteSession"
        ? { ...record(response.data), kind: "session_delete" }
        : response.data,
    );
    if (operation === "deleteWorkspace" || operation === "deleteSession") {
      this.inventoryRevision++;
      // Clear private data atomically. Keep watches so visible resources reload immediately.
      this.clearResources();
    }
    const result = record(response.data);
    if (operation === "resolveOperation" && result.run_id) {
      const scope = { run_id: text(result.run_id), operation_id: text(result.id) };
      for (const query of runOperationQueries) this.refresh(query, scope);
    } else if (operation === "updateHyperWorkspacePolicy") {
      const workspace_id = options.path?.workspace_id;
      if (workspace_id) {
        const source = { path: { workspace_id } };
        const observed = record(this.snapshot(this.key("getHyperWorkspacePolicy", source)).data);
        if (result.workspace_id === workspace_id && result.database_epoch === observed.database_epoch &&
            number(result.version) >= number(observed.version))
          this.set("getHyperWorkspacePolicy", source, result);
        for (const query of workspaceIntakeQueries) this.refresh(query, { workspace_id });
      }
    } else if (operation === "reviseHyperMemory" || operation === "forgetHyperMemory" || operation === "confirmHyperMemory") {
      const memory_id = options.path?.memory_id;
      this.refresh("listHyperMemories");
      this.refresh("getHyperMemory", { memory_id });
      this.refresh("listHyperContextSources", { memory_id });
    } else if ((operation === "createHyperObjective" || operation === "submitHyperObjectiveInput" ||
      operation === "retryHyperConversationTurn") && result.turn_id && result.conversation_id) {
      const conversation_id = text(result.conversation_id);
      this.refresh("listHyperConversations");
      this.refresh("getHyperConversation", { conversation_id });
      this.refresh("listHyperConversationTurns", { conversation_id });
    } else if (operation === "markHyperConversationRead") {
      this.refresh("listHyperConversations");
      this.refresh("getHyperConversation", { conversation_id: options.path?.conversation_id });
      this.refresh("listHyperNotifications", { reminderCounts: true });
    } else if (operation === "deleteHyperConversation") {
      const conversation_id = options.path?.conversation_id;
      this.refresh("listHyperConversations");
      this.refresh("getHyperConversation", { conversation_id });
      this.refresh("listHyperConversationTurns", { conversation_id });
      this.refresh("listHyperObjectives");
      this.refresh("listHyperNotifications");
      this.refresh("getHyperTask");
    } else if (operation === "clearHyperObjectiveContext") {
      const objective_id = options.path?.objective_id;
      this.refresh("getHyperObjectiveContext", { objective_id });
      this.refresh("getHyperObjective", { objective_id });
      this.refresh("listHyperObjectives");
    } else if (
      [
        "createHyperObjective",
        "submitHyperObjectiveInput",
        "pauseHyperObjective",
        "resumeHyperObjective",
        "stopHyperObjective",
        "withdrawHyperFileHandoff",
        "resolveHyperTarget",
        "answerHyperTargetResolution",
        "adoptHyperTask",
      ].includes(operation)
    ) {
      const objective_id =
        options.path?.objective_id || text(record(response.data).objective_id);
      if (operation === "createHyperObjective" || operation === "submitHyperObjectiveInput") {
        this.refresh("listHyperConversations");
        this.refresh("getHyperConversation");
      }
      this.refresh("listHyperObjectives");
      this.refresh("getHyperObjective", { objective_id });
      this.refresh("getHyperRestoreReview", { objective_id });
      this.refresh("listHyperObjectiveInputs", { objective_id });
      this.refresh("listHyperTargetResolutions", { objective_id });
      this.refresh("listHyperContextSources", { objective_id });
      if (operation === "adoptHyperTask") this.refresh("listHyperAdoptionCandidates");
      this.refresh("listHyperRequirements", { objective_id });
      this.refresh("listHyperDeliveryOutcomes", { objective_id });
      this.refresh("listHyperTasks", { objective_id });
      this.refresh("getHyperTask", { objective_id });
      this.refresh("listHyperTaskDependencies", { objective_id });
    } else if (operation === "setHyperTaskPriority") {
      const objective_id = text(record(response.data).objective_id);
      this.refresh("getHyperObjective", { objective_id });
      this.refresh("listHyperObjectives");
      this.refresh("listHyperTasks", { objective_id });
      this.refresh("getHyperTask", { task_id: options.path?.task_id });
    } else if (
      [
        "pauseHyperTask",
        "resumeHyperTask",
        "stopHyperTask",
        "detachHyperTask",
        "updateHyperTaskExecutionSettings",
      ].includes(operation)
    ) {
      const objective_id = text(record(response.data).objective_id);
      const task_id = options.path?.task_id;
      this.refresh("getHyperTask", { objective_id, task_id });
      this.refresh("listHyperMemories", { objective_id, task_id });
      this.refresh("getHyperMemory", { objective_id, task_id });
      this.refresh("listHyperContextSources", { objective_id });
      this.refresh("listHyperTasks", { objective_id });
      this.refresh("listHyperRequirements", { objective_id });
      this.refresh("listHyperDeliveryOutcomes", { objective_id });
      this.refresh("getHyperObjective", { objective_id });
      this.refresh("listHyperObjectives");
    } else if (operation === "decideHyperWorkspacePurpose") {
      const workspace_id = options.path?.workspace_id;
      this.refresh("getHyperWorkspaceProfile", { workspace_id });
      if (record(options.body).decision === "accept") {
        this.refresh("getWorkspace", { workspace_id });
        this.refresh("listHyperWorkspaces");
      }
    } else if (operation === "updateHyperNotificationPreferences") {
      const observed = record(this.snapshot(this.key("getHyperNotificationPreferences")).data);
      if (result.database_epoch === observed.database_epoch && number(result.version) >= number(observed.version))
        this.set("getHyperNotificationPreferences", {}, result);
      else this.refresh("getHyperNotificationPreferences");
      this.refresh("listHyperNotifications", { reminderCounts: true });
      if (typeof record(options.body).progress_in_conversation === "boolean" &&
        result.progress_in_conversation !== observed.progress_in_conversation) {
        this.refresh("listHyperConversations");
        this.refresh("getHyperConversation");
      }
    } else if (operation === "markHyperNotificationRead") {
      this.refresh("listHyperNotifications", { objective_id: text(record(response.data).objective_id) });
    } else if (operation === "updateHyperAgent") this.refresh("getHyperAgent");
    else this.refresh();
    return response;
  }
  private directoryPages = new WeakMap<QueryState, Promise<boolean>>();
  appendDirectoryPage(operation: DirectoryOperation) {
    const key = this.key(operation);
    const initial = this.snapshot(key);
    const data = record(initial.data);
    if (!data.next_cursor || initial.loading) return Promise.resolve(false);
    const pending = this.directoryPages.get(initial);
    if (pending) return pending;

    const epoch = this.epoch;
    const revision = this.inventoryRevision;
    const current = () => epoch === this.epoch && revision === this.inventoryRevision &&
      this.snapshot(key) === initial;
    const page = nextDirectoryPage(this.request, operation, data, current)
      .then(result => {
        if (!result || !current()) return false;
        this.observeActivity(operation, result.newRows);
        this.set(operation, {}, result.data);
        return true;
      })
      .finally(() => this.directoryPages.delete(initial));
    this.directoryPages.set(initial, page);
    return page;
  }
  async list(operation: OperationId, options: RequestOptions = {}) {
    const epoch = this.epoch,
      revision = this.inventoryRevision;
    const readPage = async (pageOptions: RequestOptions) => {
      const response = await this.request(operation, pageOptions);
      if (epoch !== this.epoch || revision !== this.inventoryRevision)
        throw new Error("The resource list changed. Refresh and try again.");
      return record(response.data);
    };
    for (let attempt = 0; ; attempt++) {
      try {
        const start = attempt ? firstPage(options) : options;
        let page = await readPage(start);
        const combined = records(page.items),
          snapshot = text(page.snapshot_cursor);
        const seen = new Set<string>();
        let cursor = text(page.next_cursor);
        while (cursor) {
          if (seen.has(cursor))
            throw new Error("CoreService repeated a pagination cursor.");
          seen.add(cursor);
          page = await readPage({
            ...start,
            query: {
              ...start.query,
              cursor,
              ...(snapshot ? { snapshot_cursor: snapshot } : {}),
            },
          });
          combined.push(...records(page.items));
          cursor = text(page.next_cursor);
        }
        return combined;
      } catch (error) {
        if (attempt || !snapshotExpired(error)) throw error;
      }
    }
  }
  async follow(link: string, signal?: AbortSignal) {
    if (!link.startsWith("/api/v1/"))
      throw new Error(
        "Snapshot links must reference CoreService API resources.",
      );
    const url = new URL(link, "http://core.local");
    for (const operation of operations.filter((o) => o.method === "GET")) {
      const names: string[] = [];
      const expression = operation.path.replace(
        /\{([^}]+)\}/g,
        (_, name: string) => {
          names.push(name);
          return "([^/]+)";
        },
      );
      const match = url.pathname.match(new RegExp(`^${expression}$`));
      if (!match) continue;
      const path = Object.fromEntries(
        names.map((name, index) => [
          name,
          decodeURIComponent(match[index + 1]),
        ]),
      );
      const query = Object.fromEntries(
        [...url.searchParams].map(([name]) => [
          name,
          url.searchParams.getAll(name).length > 1
            ? url.searchParams.getAll(name)
            : url.searchParams.get(name),
        ]),
      );
      return this.request(operation.id as OperationId, { path, query, signal });
    }
    throw new Error("Unknown snapshot continuation resource.");
  }
}
