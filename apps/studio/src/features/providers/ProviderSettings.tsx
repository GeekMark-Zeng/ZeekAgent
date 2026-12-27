import { useEffect, useRef, useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  text,
  number,
  sourceLabel,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button, Badge, IconButton, Tabs, Toggle } from "../../../../../packages/design-system/ui";
import { ProviderMark } from "./ProviderMark";
import { Localized } from "../../../../../packages/design-system/i18n";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { ModelEditor } from "./ModelEditor";
import {
  emptyModel,
  replaceProfile,
  type ModelProfile,
} from "../../../../../packages/client-core/providers/model-profiles";
import { ProviderConnection } from "./ProviderConnection";
import { ModelTestButton, type ModelProbe } from "./ModelTestButton";
import { BuiltinProviders } from "./BuiltinProviders";
import { DataView } from "../shared/DataView";
import { ModelDiscovery } from "./ModelDiscovery";
import { providerDefinitionIssues } from "../../../../../packages/client-core/providers/provider-definition";
import { modelIdentityHint, supportsModelDiscovery } from "../../../../../packages/client-core/providers/provider-options";
export function ProviderSettings({
  onDirtyChange,
}: {
  onDirtyChange?: (dirty: boolean) => void;
}) {
  const { api, openAction, notice, workspaceId } = useClient();
  const listOptions = workspaceId
    ? { query: { workspace_id: workspaceId } }
    : {};
  const providers = useQuery("listProviders", listOptions);
  const [selectedId, setSelectedId] = useState("");
  const [section, setSection] = useState(
    providers.rows.length ? "Configured providers" : "Built-in providers",
  );
  const id = selectedId || text(providers.rows[0]?.id);
  const query = useQuery("getProvider", { path: { provider_id: id } }, !!id);
  const provider = query.row;
  const definition = record(provider.definition);
  const models = records(definition.model_profiles);
  const inherited =
    !!workspaceId && text(record(provider.source).scope).startsWith("user");
  const [tab, setTab] = useState("Models");
  const [editor, setEditor] = useState<{
    model: ModelProfile | RecordValue;
    originalName?: string;
    base: RecordValue;
  } | null>(null);
  const [candidates, setCandidates] = useState<RecordValue[]>([]);
  const editingProvider = editor?.base;
  useEffect(() => {
    setCandidates([]);
    if (!editingProvider || !supportsModelDiscovery(record(editingProvider.definition))) return;
    let active = true;
    // Only read local observations. Never start a provider request on a keystroke.
    void api.list("listProviderModels", {
      path: { provider_id: text(editingProvider.id) },
      query: { limit: 200 },
    })
      .then(rows => {
        if (active) setCandidates(rows.filter(row => row.kind === "discovered"));
      })
      .catch(() => {});
    return () => { active = false; };
  }, [api, editingProvider]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [connectionDirty, setConnectionDirty] = useState(false);
  useEffect(
    () => onDirtyChange?.(!!editor || busy || connectionDirty),
    [editor, busy, connectionDirty, onDirtyChange],
  );
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const [modelJobs, setModelJobs] = useState<Record<string, ModelProbe>>({});
  const probeKey = (model: string) => JSON.stringify([workspaceId, id, provider.version, model]);
  const previousList = useRef(providers.data);
  useEffect(() => {
    if (previousList.current === providers.data) return;
    previousList.current = providers.data;
    if (
      selectedId &&
      providers.loaded &&
      !providers.error &&
      !record(providers.data).next_cursor &&
      !providers.rows.some((row) => row.id === selectedId)
    ) {
      setSelectedId("");
      setEditor(null);
    }
  }, [providers.data, providers.loaded, providers.error, selectedId]);
  useEffect(() => {
    setSelectedId("");
    setEditor(null);
  }, [workspaceId]);
  const select = (id: string) => {
    setSelectedId(id);
    setEditor(null);
    setError("");
    setTab("Models");
  };
  const saveModel = async (model: ModelProfile) => {
    if (!editor) return;
    setBusy(true);
    try {
      const next = replaceProfile(
        record(editor.base.definition),
        model,
        editor.originalName,
      );
      const issues = providerDefinitionIssues(next);
      if (issues.length) throw new Error(issues.join("\n"));
      await request("patchProvider", {
        path: { provider_id: text(editor.base.id) },
        headers: versionHeaders(editor.base),
        body: { definition: next },
      });
      setEditor(null);
      setError("");
      api.refresh("listProviders");
      api.refresh("getProvider");
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const testModel = async (model: string) => {
    const key = probeKey(model);
    const update = (value: ModelProbe) => setModelJobs(current => ({ ...current, [key]: value }));
    update("sending");
    try {
      const response = await api.mutate("testProvider", {
        path: { provider_id: id },
        body: { test_kind: "chat", model_ref: `${id}/${model}` },
      });
      const jobId = text(record(response.data).job_id);
      update(jobId ? { jobId } : "failed");
    } catch {
      update("failed");
    }
  };
  return (
    <Localized>
      <section className="provider-settings">
        <div className="provider-intro">
          <Tabs
            items={["Built-in providers", "Configured providers"]}
            value={section}
            onChange={setSection}
          />
          <Button
            icon="plus"
            iconOnly={false}
            onClick={() =>
              openAction({
                operation: "createProvider",
                initial: {
                  definition: {
                    name: "",
                    protocol: "openai_responses",
                    base_url: "https://api.openai.com/v1",
                    credential_ref: null,
                    model_profiles: [],
                  },
                  write_scope: workspaceId
                    ? { scope: "workspace", workspace_id: workspaceId }
                    : { scope: "user" },
                  enabled: true,
                },
                onSuccess: (row) => {
                  select(text(row.id));
                  setSection("Configured providers");
                },
              })
            }
          >
            New provider
          </Button>
        </div>
        {providers.error ? (
          <div className="error-panel provider-catalog-error" role="alert">
            <span>{providers.error.message}</span>
            <Button icon="refresh" disabled={providers.loading}
              onClick={() => void providers.reload().catch(() => {})}>Retry</Button>
          </div>
        ) : section === "Built-in providers" ? (
          <BuiltinProviders
            providers={providers.rows}
            onConnected={(row) => {
              select(text(row.id));
              setSection("Configured providers");
            }}
          />
        ) : (
          <div className="provider-layout">
            <nav className="provider-list" aria-label="Providers">
              {providers.rows.map((row) => {
                const profile = record(row.definition);
                const name = text(profile.name);
                const count = records(profile.model_profiles).length;
                return (
                  <button
                    key={text(row.id)}
                    className={id === row.id ? "selected" : ""}
                    aria-current={id === row.id ? "true" : undefined}
                    onClick={() => select(text(row.id))}
                  >
                    <ProviderMark name={name} />
                    <span>
                      <strong data-no-i18n>{name}</strong>{" "}
                      <small>
                        {count} {count === 1 ? "model" : "models"} · {sourceLabel(row.source)}
                      </small>
                    </span>
                  </button>
                );
              })}
              <p>
                Protocols, endpoints, and credentials belong to providers. Token
                limits and capabilities belong to individual models.
              </p>
              {!!providers.row.next_cursor && (
                <Button
                  onClick={() =>
                    void api
                      .list("listProviders", listOptions)
                      .then((rows) =>
                        api.set("listProviders", listOptions, {
                          ...providers.row,
                          items: rows,
                          next_cursor: null,
                        }),
                      )
                      .catch((error) => notice(error.message))
                  }
                >
                  Load more
                </Button>
              )}
            </nav>
            <div className="provider-content">
              {id ? (
                <>
                  <div className="provider-heading">
                    <div className="provider-heading-summary">
                      <h2 data-no-i18n>{text(definition.name)}</h2>
                      <p>
                        {text(definition.protocol)} ·{" "}
                        {text(definition.base_url)}
                      </p>
                    </div>
                    <div
                      className="provider-heading-actions"
                      role="group"
                      aria-label="Provider actions"
                    >
                      <Badge>{sourceLabel(provider.source)}</Badge>
                      <Toggle
                        disabled={inherited}
                        label={`Enable provider ${text(definition.name)}`}
                        checked={provider.enabled !== false}
                        onChange={() =>
                          void api
                            .mutate("patchProvider", {
                              path: { provider_id: id },
                              headers: versionHeaders(
                                provider,
                                query.response?.headers.etag,
                              ),
                              body: { enabled: provider.enabled === false },
                            })
                            .catch((error) => notice(error.message))
                        }
                      />
                      <Button
                        icon="edit"
                        iconOnly={false}
                        disabled={busy || !provider.id || inherited}
                        onClick={() =>
                          openAction({
                            operation: "patchProvider",
                            options: { path: { provider_id: id } },
                            onSuccess: (row) => select(text(row.id)),
                          })
                        }
                      >
                        Edit provider
                      </Button>
                      <Button
                        icon="trash"
                        iconOnly={false}
                        disabled={busy || !provider.id || inherited}
                        onClick={() =>
                          openAction({
                            operation: "deleteProvider",
                            options: { path: { provider_id: id } },
                          })
                        }
                      >
                        Delete provider
                      </Button>
                    </div>
                  </div>
                  {inherited && (
                    <div className="provider-inherited-note">
                      <span>Inherited from user settings</span>
                      <Button
                        icon="edit"
                        iconOnly={false}
                        disabled={busy}
                        onClick={() =>
                          openAction({
                            operation: "createProvider",
                            initial: {
                              definition: structuredClone(definition),
                              enabled: provider.enabled,
                              write_scope: {
                                scope: "workspace",
                                workspace_id: workspaceId,
                              },
                            },
                            onSuccess: (row) => {
                              select(text(row.id));
                              api.refresh("listProviders");
                            },
                          })
                        }
                      >
                        Override in workspace
                      </Button>
                    </div>
                  )}
                  <Tabs
                    items={["Models", "Connection"]}
                    value={tab === "Provider adapter" ? "Connection" : tab}
                    onChange={(value) => {
                      setTab(value);
                      setEditor(null);
                    }}
                  />
                  <div className="provider-tab-body">
                    {!!records(provider.diagnostics).length && (
                      <details className="provider-diagnostics">
                        <summary>Diagnostics</summary>
                        <DataView value={provider.diagnostics} />
                      </details>
                    )}
                    {tab === "Models" ? (
                      editor ? (
                        <ModelEditor
                          key={editor.originalName || "new"}
                          initial={editor.model}
                          definition={record(editor.base.definition)}
                          candidates={candidates}
                          onSave={(model) => void saveModel(model)}
                          onCancel={() => setEditor(null)}
                          error={error}
                          busy={busy}
                        />
                      ) : (
                        <>
                          <div className="provider-model-toolbar">
                            <span>
                              {models.length} {models.length === 1 ? "configured model" : "configured models"}
                            </span>
                            <div className="actions">
                              <ModelDiscovery
                                key={id}
                                provider={provider}
                                disabled={
                                  busy ||
                                  inherited ||
                                  !supportsModelDiscovery(definition)
                                }
                              />
                              <Button
                                primary
                                icon="plus"
                                disabled={inherited}
                                iconOnly={false}
                                onClick={() =>
                                  setEditor({
                                    model: emptyModel(),
                                    base: structuredClone(provider),
                                  })
                                }
                              >
                                Add model
                              </Button>
                            </div>
                          </div>
                          <p className="muted small">
                            {modelIdentityHint(definition)}
                          </p>
                          {!supportsModelDiscovery(definition) && (
                            <p className="inline-notice">
                              This integration requires explicit model or
                              deployment IDs. Model discovery is not supported.
                            </p>
                          )}
                          {models.map((model) => (
                            <article
                              className="configured-model"
                              key={text(model.name)}
                            >
                              <div className="configured-model-main">
                                <div>
                                  <strong data-no-i18n>{text(model.name)}</strong>
                                  <details className="model-reference-details">
                                    <summary>Model reference</summary>
                                    <code data-no-i18n>
                                      {id}/{text(model.name)}
                                    </code>
                                  </details>
                                </div>
                                <Button
                                  icon="edit"
                                  disabled={inherited}
                                  iconOnly={false}
                                  aria-label={`Edit ${text(model.name)}`}
                                  onClick={() =>
                                    setEditor({
                                      model: structuredClone(model),
                                      originalName: text(model.name),
                                      base: structuredClone(provider),
                                    })
                                  }
                                >
                                  Edit
                                </Button>
                                <IconButton
                                  icon="trash"
                                  disabled={inherited}
                                  label={`Remove ${text(model.name)}`}
                                  onClick={() =>
                                    openAction({
                                      operation: "patchProvider",
                                      title: `Remove ${text(model.name)}`,
                                      options: {
                                        path: { provider_id: id },
                                        headers: versionHeaders(
                                          provider,
                                          query.response?.headers.etag,
                                        ),
                                      },
                                      initial: {
                                        definition: {
                                          ...definition,
                                          model_profiles: records(
                                            definition.model_profiles,
                                          ).filter(
                                            (item) => item.name !== model.name,
                                          ),
                                        },
                                      },
                                    })
                                  }
                                />
                              </div>
                              <div className="model-limits">
                                <div>
                                  <strong>
                                    {typeof model.context_window_tokens ===
                                    "number"
                                      ? model.context_window_tokens.toLocaleString()
                                      : "Not set"}
                                  </strong>
                                  Context window
                                </div>
                                <div>
                                  <strong>
                                    {number(
                                      model.max_output_tokens,
                                    ).toLocaleString()}
                                  </strong>
                                  Output tokens
                                </div>
                                {model.reasoning === true && (
                                  <div>
                                    <strong
                                      data-no-i18n={!!model.reasoning_effort}
                                    >
                                      {text(model.reasoning_effort) ||
                                        "Provider default"}
                                    </strong>
                                    Reasoning effort
                                  </div>
                                )}
                              </div>
                              <div className="model-capabilities">
                                {[
                                  ["vision", "Vision"],
                                  ["tool_calling", "Tools"],
                                  ["structured_output", "Structured"],
                                  ["reasoning", "Reasoning"],
                                ]
                                  .filter(([key]) => model[key])
                                  .map(([key, label]) => (
                                    <Badge key={key}>{label}</Badge>
                                  ))}
                              </div>
                              <ModelTestButton
                                disabled={busy}
                                probe={modelJobs[probeKey(text(model.name))]}
                                onTest={() => void testModel(text(model.name))}
                                onOpenAdapter={inherited ? undefined : () => setTab("Provider adapter")}
                              />
                            </article>
                          ))}
                        </>
                      )
                    ) : (
                      <fieldset
                        className="settings-form-content"
                        disabled={inherited}
                      >
                        <ProviderConnection
                          key={`${id}:${tab}`}
                          provider={provider}
                          showAdapterSettings={tab === "Provider adapter"}
                          onDirtyChange={setConnectionDirty}
                        />
                      </fieldset>
                    )}
                  </div>
                </>
              ) : (
                <div className="empty">
                  Add a provider to configure your models.
                </div>
              )}
            </div>
          </div>
        )}
      </section>
    </Localized>
  );
}
