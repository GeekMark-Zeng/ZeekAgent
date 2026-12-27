import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import {
  defaultValue,
  getOperation,
  humanize,
  validateBody,
  resolveSchema,
} from "../../../../../packages/client-core/settings/schema-tools";
import { record, text } from "../../../../../packages/client-core/records";
import { Button, DialogTitle, Field, Glyph, IconButton, type IconName } from "../../../../../packages/design-system/ui";
import { SessionFields } from "./SessionFields";
import { UsageDialog } from "../conversation/UsageDialog";
import { DraftSessionCreation } from "../../../../../packages/client-core/conversation/draft-session";
import { ProviderEditorDialog } from "../providers/ProviderEditorDialog";
import { ProviderEditDialog } from "../providers/ProviderEditDialog";
import { ProviderDeleteDialog } from "../providers/ProviderDeleteDialog";
import { ProviderScopeDialog } from "../providers/ProviderScopeDialog";
import { ResourceInputs } from "./ResourceInputs";
import { referenceName } from "./schema-presentation";
import { SchemaFields } from "./SchemaFields";
import { DataView } from "./DataView";
import { OperationResult } from "./OperationResult";
import { lockedBody, previewBlocked } from "./result-actions";
import { CheckpointImpact } from "../conversation/CheckpointRecoveryPreview";
import { useModalFocus } from "./use-modal-focus";
import { Localized } from "../../../../../packages/design-system/i18n";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { ResourceDeleteDialog } from "../workspaces/ResourceDeleteDialog";
import { WorkspaceEditDialog } from "../workspaces/WorkspaceEditDialog";
import { ConversationSearchDialog } from "../conversation/ConversationSearchDialog";
import { chooseDirectory, uploadFile, downloadFile } from "../../../../../packages/desktop-bridge/channel-client";

export function ActionDialog() {
  const { dialog } = useClient();
  if (dialog?.operation === "getSessionContextWindow" && dialog.options?.path?.session_id)
    return <UsageDialog key={dialog.options.path.session_id} sessionId={dialog.options.path.session_id} />;
  if (dialog?.operation === "searchMessages") return <ConversationSearchDialog />;
  if (dialog?.operation === "migrateProviderScope" && dialog.options?.path?.provider_id)
    return <ProviderScopeDialog key={dialog.options.path.provider_id} />;
  if (
    dialog?.operation === "patchProvider" &&
    dialog.options?.path?.provider_id &&
    !dialog.lockedFields?.length
  )
    return <ProviderEditDialog key={dialog.options.path.provider_id} />;
  if (dialog?.operation === "deleteProvider" && dialog.options?.path?.provider_id)
    return <ProviderDeleteDialog key={dialog.options.path.provider_id} />;
  if (dialog?.operation === "patchWorkspace" && dialog.options?.path?.workspace_id)
    return <WorkspaceEditDialog key={dialog.options.path.workspace_id} />;
  if (dialog?.operation === "deleteWorkspace" || dialog?.operation === "deleteSession")
    return <ResourceDeleteDialog key={`${dialog.operation}:${JSON.stringify(dialog.options)}`} />;
  if (dialog?.operation === "createProvider" && !dialog.lockedFields?.length)
    return (
      <ProviderEditorDialog
        key={`${dialog.operation}:${JSON.stringify(dialog.options)}:${JSON.stringify(dialog.initial)}`}
      />
    );
  return dialog ? (
    <ActionForm
      key={`${dialog.operation}:${JSON.stringify(dialog.options)}:${JSON.stringify(dialog.initial)}`}
    />
  ) : null;
}
const actionIcons: Record<string, IconName> = {
  MCP: "plug",
  Agents: "users",
  Skills: "book",
  Memories: "brain",
  Plugins: "puzzle",
  Workspaces: "folder",
  Workflows: "graph",
  Credentials: "key",
  Sessions: "chat",
  Settings: "settings",
};
const submitLabels: Record<string, string> = {
  createAgent: "Create agent",
  createSkill: "Create skill",
  createMcpServer: "Add server",
  createMemory: "Save memory",
  searchMemories: "Search",
  createWorkspace: "Add workspace",
  createCredential: "Save credential",
  createWorkflow: "Create workflow",
  planSkillImport: "Preview import",
  planPluginImport: "Preview import",
};

function ActionForm() {
  const {
    dialog: active,
    closeDialog,
    api,
    notice,
    workspaceId,
    selectWorkspace,
    selectSession,
  } = useClient();
  const dialog = active!;
  const spec = getOperation(dialog.operation);
  const [body, setBody] = useState<unknown>(() =>
    spec.id === "createSessionFromMessage"
      ? {
          workspace_id: workspaceId || null,
          execution_mode: "trusted_local",
          ...record(dialog.initial ?? dialog.options?.body),
        }
      : (dialog.initial ?? dialog.options?.body ?? (spec.body ? defaultValue(spec.body) : undefined)),
  );
  const [path, setPath] = useState(dialog.options?.path || {});
  const [query, setQuery] = useState(dialog.options?.query || {});
  const [headers, setHeaders] = useState(dialog.options?.headers || {});
  const [json, setJson] = useState(false);
  const [busy, setBusy] = useState(false);
  const [choosingFolder, setChoosingFolder] = useState(false);
  const sessionCreation = useRef(new DraftSessionCreation());
  const [sessionAttempted, setSessionAttempted] = useState(false);
  const blocked = busy || choosingFolder;
  const [result, setResult] = useState<unknown>();
  const [error, setError] = useState<Error | null>(null);
  const [issues, setIssues] = useState<string[]>([]);
  const panel = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (!issues.length && !error) return;
    const target = panel.current?.querySelector<HTMLElement>(
      '.schema-cell [aria-invalid="true"], .error-panel[tabindex]',
    );
    target?.focus({ preventScroll: true });
    target?.scrollIntoView?.({ block: "nearest" });
  }, [issues, error]);
  useModalFocus(panel, () => {
    if (!blocked) closeDialog();
  });
  const signature = JSON.stringify({ body, path, query, headers });
  const protectedFields = dialog.lockedFields || [];
  const replay = spec.id === "resumeRun" && typeof dialog.presentation === "object" &&
    dialog.presentation.kind === "replay" ? dialog.presentation : undefined;
  const checkpointConfirmation = !!replay ||
    (spec.id === "resumeRun" && dialog.presentation === "confirmed-checkpoint");
  const protectedValues = Object.fromEntries(
    protectedFields.map((key) => [key, record(dialog.initial)[key]]),
  );
  const rawSchema = resolveSchema(spec.body);
  const visibleProperties = Object.fromEntries(
    Object.entries(record(rawSchema.properties))
      .filter(([key]) => !protectedFields.includes(key) && !(spec.id === "uploadArtifact" && key === "file"))
      .map(([key, schema]) => [
        key,
        dialog.fieldChoices?.[key] ? { enum: dialog.fieldChoices[key] } : schema,
      ]),
  );
  const formSchema = Object.keys(record(rawSchema.properties)).length
    ? {
        ...rawSchema,
        properties: visibleProperties,
        required: (Array.isArray(rawSchema.required) ? rawSchema.required : []).filter(
          (key) =>
            !protectedFields.includes(String(key)) && !(spec.id === "uploadArtifact" && key === "file"),
        ),
      }
    : rawSchema;
  const regularForm = !checkpointConfirmation && spec.id !== "createSessionFromMessage";
  const canEditJson =
    regularForm &&
    spec.id !== "createCredential" &&
    !!Object.keys(visibleProperties).length &&
    spec.content_type === "application/json";
  const resourceIcon = checkpointConfirmation ? "history" : actionIcons[spec.group];
  const toggleJson = () => {
    const body = panel.current?.querySelector(".modal-body");
    const invalid = body?.querySelector<HTMLInputElement | HTMLTextAreaElement>(
      "input:invalid,textarea:invalid",
    );
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    setJson(!json);
    setIssues([]);
    body?.scrollTo?.(0, 0);
  };
  const chooseRoot = async () => {
    setChoosingFolder(true);
    try {
      const root = await chooseDirectory();
      if (root) setBody((previous: unknown) => ({ ...record(previous), root_path: root }));
    } catch (reason) {
      notice(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setChoosingFolder(false);
    }
  };
  const importAction = ["planSkillImport", "planPluginImport", "importWorkspace"].includes(spec.id);
  const chooseSource = async (archive: boolean) => {
    setChoosingFolder(true);
    try {
      const source = archive
        ? { kind: "artifact", artifact_id: record((await uploadFile("import")).data).id }
        : { kind: "local", path: await chooseDirectory() };
      if (source.artifact_id || source.path) {
        setBody((previous: unknown) => ({ ...record(previous), source_ref: source }));
        setIssues([]);
      }
    } catch (reason) {
      notice(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setChoosingFolder(false);
    }
  };
  const requestId = useMemo(() => crypto.randomUUID(), [signature]);
  const execute = async () => {
    setError(null);
    if (replay) {
      const problem = previewBlocked(replay.preview);
      if (problem) {
        setError(new Error(problem));
        return;
      }
    }
    const invalid = [
      ...(panel.current?.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea") || []),
    ].find((input) => !input.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    const submitted = lockedBody(body, dialog.initial, protectedFields);
    const issues = spec.id === "uploadArtifact" ? [] : validateBody(spec.id, submitted);
    setIssues(issues);
    if (issues.length) return;
    setBusy(true);
    try {
      if (spec.id === "getArtifactContent") {
        const result = await downloadFile(path.artifact_id, "artifact");
        setResult(result);
        return;
      }
      const response =
        spec.id === "createSessionFromMessage"
          ? await (async () => {
              setSessionAttempted(true);
              return {
                data: await sessionCreation.current.ensure(
                  api,
                  record(submitted),
                  record(record(submitted).input),
                ),
              };
            })()
          : spec.id === "uploadArtifact"
            ? await uploadFile(
                text(record(body).purpose, "message") as "message",
                text(record(body).session_id) || undefined,
              )
            : await api.mutate(spec.id, {
                path,
                query,
                headers,
                body: submitted,
                requestId,
              });
      setResult(response.data);
      dialog.onSuccess?.(record(response.data));
      if (checkpointConfirmation) closeDialog();
      if (spec.id === "createSessionFromMessage") {
        selectWorkspace(text(record(submitted).workspace_id));
        const session = api.acceptSessionStart(response.data);
        selectSession(text(session.id));
        closeDialog();
      }
      notice(spec.method === "GET" ? "Loaded." : "Operation accepted.");
    } catch (error) {
      if (spec.id === "createSessionFromMessage" && !sessionCreation.current.settings)
        setSessionAttempted(false);
      setError(error instanceof Error ? error : new Error(String(error)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget && !blocked) closeDialog();
        }}
      >
        <section
          ref={panel}
          className={`modal ${regularForm ? "action-form" : ""} ${spec.id === "createSessionFromMessage" ? "session-dialog" : checkpointConfirmation ? "" : "large"}`}
          role="dialog"
          aria-modal="true"
          aria-label={dialog.title || humanize(spec.id)}
        >
          <header>
            <DialogTitle icon={resourceIcon}>{dialog.title || humanize(spec.id)}</DialogTitle>
            {canEditJson && result === undefined && (
              <Button
                className="schema-mode"
                icon={json ? "rows" : "code"}
                iconOnly={false}
                aria-label={json ? "Use form" : "Edit JSON"}
                disabled={blocked}
                onClick={toggleJson}
              >
                {json ? "Use form" : "JSON"}
              </Button>
            )}
            <IconButton icon="close" label="Close dialog" disabled={blocked} onClick={closeDialog} />
          </header>
          <div className="modal-body">
            {result === undefined && replay ? (
              <CheckpointImpact result={replay.preview} checkpoint={replay.checkpoint} />
            ) : result === undefined && checkpointConfirmation ? (
              <>
                <p>Continue the original run with its recorded operation results.</p>
                <div className="recovery-checkpoint-reference">
                  <Glyph name="history" size={17} />
                  <div>
                    <strong>Confirmed checkpoint</strong>
                    <code data-no-i18n>
                      {text(record(record(dialog.initial).checkpoint_ref).checkpoint_id)}
                    </code>
                  </div>
                </div>
              </>
            ) : result === undefined ? (
              <>
                {!!protectedFields.length && (
                  <details>
                    <summary>Reviewed values</summary>
                    <DataView value={protectedValues} />
                  </details>
                )}
                <div className="form-grid action-path-fields">
                  {spec.parameters
                    .filter((p) => p.in === "path")
                    .map((parameter) => (
                      <Field key={parameter.name} label={humanize(parameter.name)}>
                        <input
                          readOnly={protectedFields.length > 0}
                          value={String((parameter.in === "path" ? path : query)[parameter.name] ?? "")}
                          required={parameter.required}
                          onChange={(e) => {
                            const value = e.target.value;
                            if (parameter.in === "path")
                              setPath((current) => ({
                                ...current,
                                [parameter.name]: value,
                              }));
                            else
                              setQuery((current) => ({
                                ...current,
                                [parameter.name]: value,
                              }));
                          }}
                        />
                      </Field>
                    ))}
                  {spec.parameters.some((parameter) => parameter.name === "If-Match") && (
                    <Field label="Current version">
                      <input
                        value={headers["If-Match"] || ""}
                        readOnly={dialog.lockVersion}
                        placeholder={'"1"'}
                        onChange={(event) => setHeaders({ ...headers, "If-Match": event.target.value })}
                      />
                    </Field>
                  )}
                </div>
                {spec.parameters.some((parameter) => parameter.in === "query") && (
                  <SchemaFields
                    label="Filters"
                    schema={{
                      type: "object",
                      properties: Object.fromEntries(
                        spec.parameters
                          .filter((parameter) => parameter.in === "query")
                          .map((parameter) => [parameter.name, parameter.schema]),
                      ),
                      required: spec.parameters
                        .filter((parameter) => parameter.in === "query" && parameter.required)
                        .map((parameter) => parameter.name),
                    }}
                    value={query}
                    onChange={(value) => setQuery(record(value))}
                  />
                )}
                {spec.parameters.some((parameter) => parameter.name === "Range") && (
                  <Field label="Byte range">
                    <input
                      value={headers.Range || ""}
                      placeholder="bytes=0-65535"
                      onChange={(event) =>
                        setHeaders(
                          event.target.value
                            ? { ...headers, Range: event.target.value }
                            : Object.fromEntries(
                                Object.entries(headers).filter(([name]) => name !== "Range"),
                              ),
                        )
                      }
                    />
                  </Field>
                )}
                {spec.id === "createSessionFromMessage" && !protectedFields.length ? (
                  <fieldset
                    disabled={sessionAttempted}
                    style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}
                  >
                    <SessionFields value={record(body)} onChange={setBody} onBusyChange={setChoosingFolder} />
                    {sessionAttempted && (
                      <p className="muted small" role="status">
                        {busy
                          ? "Starting your session…"
                          : "Retry the first message to finish creating this session, or start a new session to change its setup."}
                      </p>
                    )}
                  </fieldset>
                ) : (
                  spec.body &&
                  (!protectedFields.length || Object.keys(visibleProperties).length > 0) && (
                    <ResourceInputs.Provider
                      value={{
                        agentType: text(record(record(body).definition).type),
                        workspaceId: record(body).write_scope
                          ? text(record(record(body).write_scope).workspace_id)
                          : workspaceId,
                        showErrors: issues.length > 0,
                        workspaceChoice: Object.hasOwn(actionIcons, spec.group),
                        chooseRoot:
                          spec.id === "createWorkspace" && !protectedFields.includes("root_path")
                            ? chooseRoot
                            : undefined,
                        importActions: importAction && !protectedFields.includes("source_ref") && (
                          <div className="actions schema-import-actions">
                            <Button
                              iconOnly={false}
                              icon="folder"
                              disabled={blocked}
                              onClick={() => void chooseSource(false)}
                            >
                              Choose source folder
                            </Button>
                            <Button
                              iconOnly={false}
                              icon="upload"
                              disabled={blocked}
                              onClick={() => void chooseSource(true)}
                            >
                              Choose archive
                            </Button>
                          </div>
                        ),
                      }}
                    >
                      <SchemaFields
                        schema={formSchema}
                        kind={referenceName(spec.body)}
                        json={json}
                        value={
                          Object.keys(record(rawSchema.properties)).length
                            ? Object.fromEntries(
                                Object.entries(record(body)).filter(
                                  ([key]) =>
                                    !protectedFields.includes(key) &&
                                    !(spec.id === "uploadArtifact" && key === "file"),
                                ),
                              )
                            : body
                        }
                        onChange={(value) => {
                          if (issues.length) setIssues([]);
                          setBody(lockedBody(value, dialog.initial, protectedFields));
                        }}
                        sensitive={spec.id === "createCredential"}
                      />
                    </ResourceInputs.Provider>
                  )
                )}
              </>
            ) : (
              <OperationResult operation={spec.id} value={result} path={path} input={body} />
            )}
            {result === undefined && issues.length > 0 && (
              <div className="error-panel" role="alert" tabIndex={-1}>
                {regularForm && !json ? (
                  <>
                    <strong>Check the required fields and value formats.</strong>
                    <details>
                      <summary>Validation details</summary>
                      {issues.map((issue, index) => (
                        <p key={index}>{issue}</p>
                      ))}
                    </details>
                  </>
                ) : (
                  issues.map((issue, index) => <p key={index}>{issue}</p>)
                )}
              </div>
            )}
            {error && (
              <div className="error-panel" role="alert" tabIndex={-1}>
                <strong>{error.message}</strong>
                {spec.id === "createSessionFromMessage" && sessionCreation.current.retired && (
                  <p>This session was deleted. Choose New session to start again.</p>
                )}
                {error instanceof ServiceError && (
                  <details>
                    <summary>Request details</summary>
                    <DataView value={error.detail} />
                  </details>
                )}
              </div>
            )}
            {!checkpointConfirmation && (
              <details className="service-contract-note">
                <summary>Service requirements</summary>
                <p>{spec.description}</p>
              </details>
            )}
          </div>
          <footer>
            {regularForm && <span className="schema-required-note">Required fields</span>}
            <Button disabled={blocked} onClick={closeDialog}>
              Close
            </Button>
            {result === undefined ? (
              <Button
                primary
                disabled={
                  blocked || (spec.id === "createSessionFromMessage" && sessionCreation.current.retired)
                }
                onClick={() => void execute()}
              >
                {busy
                  ? "Working…"
                  : spec.method === "GET"
                    ? "Load"
                    : spec.id === "createSessionFromMessage"
                      ? "Start session"
                      : checkpointConfirmation
                        ? replay ? "Start replay" : "Continue from checkpoint"
                        : submitLabels[spec.id] || (spec.method === "PATCH" ? "Save changes" : "Confirm")}
              </Button>
            ) : (
              <Button onClick={() => setResult(undefined)}>Back</Button>
            )}
          </footer>
        </section>
      </div>
    </Localized>
  );
}
