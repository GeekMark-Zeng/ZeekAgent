import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../../state/client-context";
import { serviceScope } from "../../../../../packages/client-core/service-scope";
import { useQuery } from "../../state/queries";
import {
  record,
  text,
  number,
  versionHeaders,
  stableKey,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import {
  request,
  uploadFile,
  type RequestOptions,
} from "../../../../../packages/desktop-bridge/channel-client";
import { IconButton, Badge, Button } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import { isInputMethodKey } from "../shared/input-method";
import { ComposerEditor } from "./ComposerEditor";
import { ComposerSettings } from "./ComposerSettings";
import { ComposerWorkspace } from "./ComposerWorkspace";
import { DraftSessionCreation } from "../../../../../packages/client-core/conversation/draft-session";
import { SteeringSubmission } from "../../../../../packages/client-core/conversation/steering-submission";
import { useComposerHeight } from "./use-composer-height";
import { useWorkspaceAvailability } from "../workspaces/use-workspace-availability";
import { WorkspaceDirectoryNotice } from "../workspaces/WorkspaceDirectoryNotice";
import { ResumeRunButton } from "./ResumeRunButton";
import { TaskRelationControl, type TaskRelation } from "./TaskRelationControl";
import { ComposerCompletions } from "./ComposerCompletions";
import { useComposerCompletions } from "./use-composer-completions";
import { SelectedSkills } from "./SelectedSkills";
import type { ComposerCompletion } from "../../../../../packages/client-core/conversation/composer-completions";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { GoalControl } from "./GoalControl";
import { goalCommand } from "../../../../../packages/client-core/conversation/goal-command";
import { useGoalControl } from "./use-goal-control";
import { HarnessPicker, useHarnessSelection } from "./HarnessPicker";
import { harnessCommand, simUnavailable } from "../../../../../packages/client-core/shared/harness-mode";
const creations = new Map<string, DraftSessionCreation>();
const requestIds = new Map<string, string>();
const steeringSubmissions = new Map<string, SteeringSubmission>();
const drafts = new Map<string, string>();
const skillDrafts = new Map<string, ComposerCompletion[]>();
export function Composer({
  session: providedSession,
  run,
  onRun,
  draftKey = "new",
  onDraftChange,
  onWorkspaceSelected,
  onSessionCreated,
  onPendingInput,
  onInputAccepted,
  onSteeringAccepted,
  toolbarTarget,
  status,
}: {
  session: RecordValue;
  run: RecordValue;
  onRun: (id: string) => void;
  draftKey?: string;
  onDraftChange?: (value: RecordValue) => void;
  onWorkspaceSelected?: (id: string) => void;
  onSessionCreated?: (session: RecordValue) => void;
  onPendingInput?: (input: RecordValue | null) => void;
  onInputAccepted?: (receipt: RecordValue) => void;
  onSteeringAccepted?: (input: RecordValue) => void;
  toolbarTarget?: HTMLElement | null;
  status?: ReactNode;
}) {
  const client = useClient();
  const { api, notice, openAction, connected, navigate } = client;
  const scope = serviceScope(client);
  const sessionId = text(providedSession.id);
  const storageKey = `${scope}:${sessionId || draftKey}`;
  const session =
    (!sessionId && creations.get(storageKey)?.settings) || providedSession;
  const goal = useGoalControl(session, run, storageKey);
  const harness = useHarnessSelection(storageKey, text(session.workspace_id));
  const retired = !sessionId && !!creations.get(storageKey)?.retired;
  const workspace = useQuery(
    "getWorkspace",
    { path: { workspace_id: text(session.workspace_id) } },
    !!session.workspace_id,
  );
  const archived = !!session.archived || !!workspace.row.archived;
  const workspaceStatus = useWorkspaceAvailability(
    session.workspace_id
      ? [{ id: session.workspace_id, version: workspace.row.version }]
      : [],
  );
  const directoryState =
    workspaceStatus.availability[text(session.workspace_id)];
  const directoryBlocked =
    !!session.workspace_id && directoryState !== "available";
  const storage = useRef(storageKey);
  storage.current = storageKey;
  const explicitModel = useRef("");
  const alive = useRef(true);
  const pending = useRef(false);
  const pendingCancellation = useRef("");
  const [creationStarted, setCreationStarted] = useState(
    () => !sessionId && creations.has(storageKey),
  );
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, [scope]);
  const [updatingSettings, setUpdatingSettings] = useState(false);
  const [draft, setDraftValue] = useState(() => drafts.get(storageKey) || "");
  const [sending, setSending] = useState(false);
  const modeCommand = harnessCommand(draft);
  const selectedMode = goal.draftStrategy ? "standard" : modeCommand?.mode ?? harness.selected;
  const messageText = modeCommand?.text ?? draft;
  const isSlashCommand = !modeCommand && /^ {0,3}\/[\w-]+(?:\s|$)/.test(draft);
  const composerText = sending && !isSlashCommand ? "" : draft;
  const [selectedSkills, setSelectedSkills] = useState(
    () => skillDrafts.get(storageKey) || [],
  );
  const changeSkills = (value: ComposerCompletion[]) => {
    setSelectedSkills(value);
    if (value.length) skillDrafts.set(storageKey, value);
    else skillDrafts.delete(storageKey);
  };
  const input = useComposerHeight(composerText);
  const workspaceTrigger = useRef<HTMLButtonElement>(null);
  const setDraft = (value: string) => {
    setDraftValue(value);
    drafts.set(storage.current, value);
  };
  const [attachments, setAttachments] = useState<RecordValue[]>([]);
  const [busyAction, setBusyAction] = useState("steer");
  const busy = [
    "queued",
    "running",
    "waiting_approval",
    "waiting_input",
    "paused",
    "cancelling",
    "recovery_required",
  ].includes(text(run.status));
  const steering = busy && busyAction === "steer";
  const singleAgent = (steering ? run.harness_mode : selectedMode ?? harness.inherited) === "sim";
  const messageInput = useMemo(
    () => ({
      ...(selectedSkills.length
        ? { selected_skill_ids: selectedSkills.map((skill) => skill.id) }
        : {}),
      content_blocks: [
        ...(messageText.trim() ? [{ type: "text", text: messageText }] : []),
        ...attachments
          .filter((a) => text(a.media_type).startsWith("image/"))
          .map((a) => ({ type: "image", artifact_id: a.id, detail: "auto" })),
      ],
      attachments: attachments.map((a) => text(a.id)),
      // In Sim let the service distinguish real template names from mail, quotes and code.
      mentioned_agents: singleAgent ? [] : [
        ...new Set([...messageText.matchAll(/@([a-zA-Z0-9_-]+)/g)].map((m) => m[1])),
      ],
    }),
    [messageText, selectedSkills, attachments, singleAgent],
  );
  const inputKey = useMemo(
    () => stableKey({ scope: storageKey, input: messageInput }),
    [storageKey, messageInput],
  );
  const [taskChoice, setTaskChoice] = useState<{
    inputKey: string;
    relation: TaskRelation;
  } | null>(null);
  const taskRelation =
    taskChoice?.inputKey === inputKey ? taskChoice.relation : null;
  const [sendError, setSendError] = useState<{
    scope: string;
    message: string;
    requiresModel: boolean;
    requiresCredential: boolean;
    modelRef: string;
  } | null>(null);
  useEffect(() => {
    setSendError((current) =>
      current?.scope === storageKey &&
      current.requiresModel &&
      !!text(session.model_ref) &&
      current.modelRef !== text(session.model_ref)
        ? null
        : current,
    );
  }, [storageKey, session.model_ref]);
  const [cancellingRunId, setCancellingRunId] = useState("");
  const [uploading, setUploading] = useState(false);
  const workspaceRequired = !session.workspace_id && !steering;
  const previousWorkspaceRequired = useRef(workspaceRequired);
  useEffect(() => {
    if (previousWorkspaceRequired.current && !workspaceRequired)
      input.current?.focus();
    previousWorkspaceRequired.current = workspaceRequired;
  }, [workspaceRequired, input]);
  const chooseWorkspace = () => {
    if (
      workspaceRequired &&
      workspaceTrigger.current?.getAttribute("aria-expanded") !== "true"
    )
      workspaceTrigger.current?.click();
  };
  const choosingTask = !!taskRelation && !steering;
  const archiveBlocked = archived && !(busy && busyAction === "steer");
  const cancelling = !!run.id && cancellingRunId === text(run.id);
  const cancellable = ["queued", "running"].includes(text(run.status));
  const steeringBlocked =
    busy &&
    busyAction === "steer" &&
    (cancelling ||
      ["queued", "cancelling", "recovery_required"].includes(text(run.status)));
  const localCommand = goalCommand(draft) !== null || !!modeCommand?.only;
  const sendBlocked =
    sending ||
    retired ||
    (workspaceRequired && !localCommand) ||
    (directoryBlocked && !localCommand) ||
    archiveBlocked ||
    !connected ||
    uploading ||
    updatingSettings ||
    goal.pending ||
    (!sessionId && creationStarted && localCommand) ||
    (steeringBlocked && !localCommand) ||
    (choosingTask &&
      taskRelation?.development_action === "auto" &&
      !localCommand) ||
    (!draft.trim() && !attachments.length);
  const completion = useComposerCompletions({
    draft: composerText,
    allowMentions: !singleAgent,
    sessionId,
    workspaceId: text(session.workspace_id),
    onSkillSelect: (skill) => {
      if (!selectedSkills.some((item) => item.id === skill.id))
        changeSkills([...selectedSkills, skill]);
    },
    onSelect: (value) => {
      setDraft(value);
      input.current?.focus();
    },
  });
  const send = async () => {
    if (pending.current || sendBlocked) return;
    setSendError(null);
    pending.current = true;
    setSending(true);
    const wasDraft = !sessionId;
    try {
      if (modeCommand?.mode === "sim" && goal.draftStrategy) {
        notice("Turn off Goal before selecting Sim.");
        return;
      }
      if (selectedMode === "sim" && !harness.sim && (modeCommand || !steering)) {
        notice(simUnavailable);
        return;
      }
      if (modeCommand) {
        harness.choose(modeCommand.mode);
        if (modeCommand.only) {
          setDraft("");
          return;
        }
      }
      const goalAction = goalCommand(draft);
      if (goalAction !== null) {
        if (goalAction === "invalid") {
          notice("Use /goal, /goal on, /goal off or /goal status.");
          return;
        }
        await goal.command(goalAction);
        setDraft("");
        return;
      }
      if (isSlashCommand) {
        const [name, ...rest] = draft.trim().slice(1).split(/\s+/);
        if (
          wasDraft &&
          !["help", "agents", "skills", "mcp", "permissions"].includes(name)
        ) {
          notice("Send your first message before using session commands.");
          return;
        }
        const args =
          name === "model"
            ? { model_ref: rest.join(" ") }
            : rest.length
              ? { command: rest.join(" ") }
              : {};
        if (alive.current)
          openAction({
            operation: "executeCommand",
            ...(name === "model" && { onSuccess: () => { explicitModel.current = storageKey; } }),
            initial: {
              name,
              args,
              ...(!wasDraft
                ? {
                    session_id: sessionId,
                    expected_version: number(session.version, 1),
                  }
                : {}),
            },
          });
        return;
      }
      const input = messageInput;
      onPendingInput?.(input);
      if (wasDraft) {
        setCreationStarted(true);
        let creation = creations.get(storageKey);
        if (!creation) {
          creation = new DraftSessionCreation();
          creations.set(storageKey, creation);
        }
        const started = await creation.ensure(
          api,
          {
            ...session,
            ...(selectedMode && { harness_mode: selectedMode }),
            ...(goal.draftStrategy
              ? { verification_strategy: goal.draftStrategy }
              : {}),
          },
          input,
        );
        goal.resetDraft();
        harness.accept(record(started.run), selectedMode);
        const target = api.acceptSessionStart(started);
        drafts.delete(storageKey);
        skillDrafts.delete(storageKey);
        creations.delete(storageKey);
        if (alive.current) {
          onInputAccepted?.(started);
          setDraft("");
          setSelectedSkills([]);
          setAttachments([]);
          onSessionCreated?.(target);
          onRun(text(record(started.run).run_id));
        }
        return;
      }
      const operation = steering ? "submitRunInput" : "createTurn";
      // A work item can stage a new model while its session keeps its own
      // default. Let the service resolve that choice unless the user selected one.
      const inheritWorkItem = run.session_id === sessionId &&
        !!text(record(run.execution_limit).work_item_id) &&
        taskRelation?.development_action !== "new" &&
        (!taskRelation?.development_id || taskRelation.development_id === run.development_id) &&
        explicitModel.current !== storageKey;
      const options: RequestOptions = steering
        ? {
            path: { run_id: text(run.id) },
            headers: versionHeaders(run),
            body: {
              kind: "steer",
              input,
              expected_generation: number(run.generation, 1),
            },
          }
        : {
            path: { session_id: sessionId },
            body: {
              input,
              ...(!inheritWorkItem && { model_ref: session.model_ref ?? null }),
              busy_action: busy ? "queue" : "reject",
              ...(selectedMode && { harness_mode: selectedMode }),
              ...(taskRelation || { development_action: "auto" }),
              ...(goal.draftTarget
                ? { verification_policy_target: goal.draftTarget }
                : {}),
              ...(goal.draftStrategy
                ? { verification_strategy: goal.draftStrategy }
                : {}),
            },
          };
      const identity = `${scope}:${operation}:${stableKey(
        steering ? { path: options.path, body: options.body } : options,
      )}`;
      let response;
      if (steering) {
        let submission = steeringSubmissions.get(identity);
        if (!submission) {
          submission = new SteeringSubmission(request, options);
          steeringSubmissions.set(identity, submission);
        }
        response = await submission.submit();
        steeringSubmissions.delete(identity);
      } else {
        const requestId = requestIds.get(identity) || crypto.randomUUID();
        requestIds.set(identity, requestId);
        response = await request(operation, { ...options, requestId });
      }
      requestIds.delete(identity);
      const accepted = record(response.data);
      if (!steering) harness.accept(accepted, selectedMode);
      if (!steering) {
        goal.resetDraft();
        if (explicitModel.current === storageKey) explicitModel.current = "";
      }
      drafts.delete(storageKey);
      skillDrafts.delete(storageKey);
      creations.delete(storageKey);
      if (alive.current) {
        onInputAccepted?.(accepted);
        if (
          steering &&
          accepted.id &&
          accepted.kind === "steer" &&
          accepted.run_id === run.id
        )
          onSteeringAccepted?.(accepted);
        if (accepted.run_id && !busy) onRun(text(accepted.run_id));
        setDraft("");
        setSelectedSkills([]);
        setAttachments([]);
        setTaskChoice(null);
      }
      api.refresh();
      if (busy && !steering) notice("Turn queued.");
    } catch (error) {
      workspaceStatus.refreshAvailability();
      if (wasDraft && !creations.get(storageKey)?.settings) {
        if (!creations.get(storageKey)?.retired) creations.delete(storageKey);
        if (alive.current) setCreationStarted(false);
      }
      if (alive.current && storage.current === storageKey) {
        if (
          !wasDraft &&
          !steering &&
          error instanceof ServiceError &&
          error.code === "dependency_conflict" &&
          error.detail.status === 409 &&
          record(record(error.detail.details).service)
            .development_choice_required === true
        ) {
          setTaskChoice({ inputKey, relation: { development_action: "auto" } });
        } else {
          const message =
            error instanceof Error ? error.message : String(error);
          setSendError({
            scope: storageKey,
            message,
            modelRef: text(session.model_ref),
            requiresModel:
              error instanceof ServiceError &&
              record(record(error.detail.details).service)
                .configuration_required === "model_ref",
            requiresCredential:
              error instanceof ServiceError &&
              record(record(error.detail.details).service)
                .configuration_required === "credential_ref",
          });
          notice(message);
        }
      }
    } finally {
      pending.current = false;
      if (alive.current) onPendingInput?.(null);
      if (alive.current) setSending(false);
    }
  };
  const attach = async () => {
    setUploading(true);
    try {
      const response = await uploadFile("message", sessionId || undefined);
      setAttachments((current) => [...current, record(response.data)]);
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setUploading(false);
    }
  };
  const cancel = async () => {
    const runId = text(run.id);
    if (
      !runId ||
      !cancellable ||
      !connected ||
      pendingCancellation.current === runId
    )
      return;
    pendingCancellation.current = runId;
    setCancellingRunId(runId);
    try {
      await request("cancelRun", {
        path: { run_id: runId },
        headers: versionHeaders(run),
        body: {
          expected_version: number(run.version),
          expected_generation: number(run.generation),
        },
      });
      api.refresh();
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (pendingCancellation.current === runId) {
        pendingCancellation.current = "";
        if (alive.current) setCancellingRunId("");
      }
    }
  };
  return (
    <Localized>
      <div className="composer-wrap">
        <WorkspaceDirectoryNotice
          workspaceId={text(session.workspace_id)}
          path={text(workspace.row.root_path)}
          status={directoryState}
          checking={workspaceStatus.checking}
          onCheck={workspaceStatus.refreshAvailability}
        />
        {sendError?.scope === storageKey && (
          <div className="composer-send-error" role="alert">
            <strong>Message submission needs attention.</strong>
            <p>{sendError.message}</p>
            {sendError.requiresModel && (
              <p>
                Choose a model in the composer or configure a default model.
              </p>
            )}
            {sendError.requiresCredential && (
              <>
                <p>
                  Select or add a credential in Providers & models, then retry
                  your preserved message.
                </p>
                <Button onClick={() => navigate("settings")}>
                  Open settings
                </Button>
              </>
            )}
          </div>
        )}
        <ComposerCompletions completion={completion} anchor={input} />
        {workspaceRequired && (
          <ComposerWorkspace
            session={session}
            disabled={
              sending ||
              busy ||
              updatingSettings ||
              (!sessionId && creationStarted)
            }
            triggerRef={workspaceTrigger}
            onDraftChange={onDraftChange}
            onSelected={onWorkspaceSelected}
            onBusyChange={setUpdatingSettings}
          />
        )}
        <div className="composer">
          <SelectedSkills
            skills={selectedSkills}
            disabled={sending || (!sessionId && creationStarted)}
            onRemove={(id) =>
              changeSkills(selectedSkills.filter((skill) => skill.id !== id))
            }
          />
          <ComposerEditor
            editor={input}
            rows={3}
            aria-label="Message"
            aria-autocomplete="list"
            aria-controls={completion.open ? completion.listId : undefined}
            aria-activedescendant={completion.activeId}
            autoFocus={!sessionId && !workspaceRequired}
            readOnly={
              workspaceRequired || sending || (!sessionId && creationStarted)
            }
            placeholder={
              workspaceRequired
                ? "Select a workspace to start…"
                : busy
                  ? "Ask a follow-up or steer the task…"
                  : "Ask ZeekAgent to start a task…"
            }
            value={composerText}
            onChange={(e) => setDraft(e.target.value)}
            onFocus={() =>
              workspaceRequired ? chooseWorkspace() : completion.reopen()
            }
            onClick={chooseWorkspace}
            onPointerDown={(event) => {
              if (workspaceRequired) event.preventDefault();
            }}
            onBlur={completion.dismiss}
            onKeyDown={(e) => {
              if (!modeCommand && completion.onKeyDown(e)) return;
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !isInputMethodKey(e.nativeEvent)
              ) {
                e.preventDefault();
                void send();
              }
            }}
          />
          {!!attachments.length && (
            <div className="attachment-list">
              {attachments.map((a) => (
                <span key={text(a.id)}>
                  <Badge>{text(a.filename) || text(a.id)}</Badge>
                  <IconButton
                    icon="close"
                    label="Remove attachment"
                    disabled={sending || (!sessionId && creationStarted)}
                    onClick={() =>
                      setAttachments((current) =>
                        current.filter((item) => item.id !== a.id),
                      )
                    }
                  />
                </span>
              ))}
            </div>
          )}
          <ComposerSettings
            session={session}
            disabled={sending || (!sessionId && creationStarted)}
            onBusyChange={setUpdatingSettings}
            onModelChoice={() => { explicitModel.current = storageKey; }}
            onDraftChange={onDraftChange}
            toolbarTarget={toolbarTarget}
            running={busy}
            busyAction={busyAction}
            onBusyActionChange={setBusyAction}
          >
            {({ permissions, controls }) => (
              <div className="composer-toolbar">
                <div className="composer-context">
                  <IconButton
                    icon="attach"
                    label={uploading ? "Uploading…" : "Attach text or images"}
                    disabled={
                      uploading ||
                      workspaceRequired ||
                      sending ||
                      !connected ||
                      (!sessionId && creationStarted)
                    }
                    onClick={() => void attach()}
                  />
                  {permissions}
                  <HarnessPicker
                    value={selectedMode}
                    inherited={harness.inherited}
                    sim={harness.sim}
                    enableGoal={
                      busy || updatingSettings || isSlashCommand || modeCommand ? undefined : goal.enableDraft
                    }
                    disabled={!!goal.draftStrategy || sending || (!sessionId && creationStarted)}
                    choose={mode => {
                      if (modeCommand) setDraft(modeCommand.text);
                      harness.choose(mode);
                    }}
                  />
                  <GoalControl
                    enabled={goal.enabled}
                    pending={goal.pending}
                    disabled={
                      !connected ||
                      sending ||
                      updatingSettings ||
                      (!sessionId && creationStarted)
                    }
                    hint={goal.hint}
                    onClose={() => void goal.command("off").catch(() => {})}
                  />
                </div>
                <div className="composer-actions">
                  {controls}
                  {run.status === "paused" && !localCommand ? (
                    <ResumeRunButton
                      run={run}
                      blocked={directoryBlocked || updatingSettings}
                      onRun={onRun}
                    />
                  ) : busy && !localCommand ? (
                    <IconButton
                      className="send-button stop-button"
                      icon={
                        cancellable || run.status === "cancelling"
                          ? "stop"
                          : "clock"
                      }
                      label={
                        cancelling || run.status === "cancelling"
                          ? "Stopping…"
                          : run.status === "waiting_approval"
                            ? "Waiting for approval"
                            : run.status === "waiting_input"
                              ? "Waiting for your answer"
                              : run.status === "recovery_required"
                                ? "Recovery required"
                                : "Cancel run"
                      }
                      disabled={!connected || cancelling || !cancellable}
                      onClick={() => void cancel()}
                    />
                  ) : (
                    <IconButton
                      className="send-button"
                      icon="send"
                      label="Send message"
                      disabled={sendBlocked}
                      onClick={() => void send()}
                    />
                  )}
                </div>
              </div>
            )}
          </ComposerSettings>
        </div>
        {!sessionId && sending && creationStarted && !onPendingInput && (
          <p className="composer-retry-note" role="status">
            Starting your session…
          </p>
        )}
        {retired && (
          <p className="composer-retry-note" role="status">
            This session was deleted. Choose New session to start again.
          </p>
        )}
        {archiveBlocked && (
          <p className="composer-retry-note" role="status">
            Restore the archived workspace or session before starting a new
            turn.
          </p>
        )}
        {!retired && !sessionId && creationStarted && !sending && (
          <p className="composer-retry-note">
            Retry the first message to finish creating this session, or start a
            new session to change its setup.
          </p>
        )}
        <div className="composer-footer">
          <div className="composer-help">
            <span>
              <kbd>/</kbd> Commands and skills
              {!singleAgent && <> <kbd>@</kbd> Agents</>}
            </span>
            {busy &&
              run.status !== "paused" &&
              connected &&
              !steeringBlocked && (
                <span className="composer-running-hint">
                  {busyAction === "steer"
                    ? "Press Enter to steer the running task"
                    : "Press Enter to queue the next turn"}
                </span>
              )}
          </div>
          {status}
        </div>
        {choosingTask && taskRelation && (
          <TaskRelationControl
            sessionId={sessionId}
            disabled={sending || !connected}
            value={taskRelation}
            onChange={(relation) => setTaskChoice({ inputKey, relation })}
          />
        )}
      </div>
    </Localized>
  );
}
