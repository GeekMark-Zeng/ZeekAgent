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
} from "../../state/records";
import { Button, Badge, Glyph, IconButton, Tabs, Toggle } from "../../ui";
import { Localized } from "../../i18n";
import { request } from "../../bridge/channel-client";
import { ModelEditor } from "./ModelEditor";
import {
  emptyModel,
  replaceProfile,
  type ModelProfile,
} from "./model-profiles";
import { ProviderConnection } from "./ProviderConnection";
import { FallbackEditor } from "./FallbackEditor";
import { JobMonitor } from "../shared/JobMonitor";
import { OperationMenu } from "../shared/OperationMenu";
import { BuiltinProviders } from "./BuiltinProviders";
import { DataView } from "../shared/DataView";
import { LoadMore } from "../shared/LoadMore";
import {
  providerDefinitionIssues,
  providerProtocols,
} from "./provider-definition";
import { modelIdentityHint, supportsModelDiscovery } from "./provider-options";
export function ProviderSettings() {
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
  const cachedModels = useQuery(
    "listProviderModels",
    { path: { provider_id: id } },
    !!id,
  );
  const provider = query.row;
  const definition = record(provider.definition);
  const [tab, setTab] = useState("Models");
  const [editor, setEditor] = useState<{
    model: ModelProfile | RecordValue;
    originalName?: string;
    base: RecordValue;
  } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState("");
  const [discovered, setDiscovered] = useState<RecordValue[]>([]);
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
  const candidates = [
    ...new Map(
      [
        ...cachedModels.rows.filter((model) => model.kind === "discovered"),
        ...discovered,
      ].map((model) => [text(model.name), model]),
    ).values(),
  ];
  useEffect(() => {
    setSelectedId("");
    setEditor(null);
    setJob("");
    setDiscovered([]);
  }, [workspaceId]);
  const select = (id: string) => {
    setSelectedId(id);
    setEditor(null);
    setError("");
    setJob("");
    setDiscovered([]);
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
  const execute = async (
    operation: "testProvider" | "discoverProviderModels",
    model?: string,
  ) => {
    setBusy(true);
    try {
      const response = await api.mutate(operation, {
        path: { provider_id: id },
        body:
          operation === "testProvider"
            ? {
                test_kind: tab === "Embeddings" ? "embedding" : "chat",
                ...(model ? { model_ref: `${id}/${model}` } : {}),
              }
            : {},
      });
      setJob(text(record(response.data).job_id));
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <section className="provider-settings">
        <div className="provider-intro">
          <div>
            <h3>Providers & models</h3>
            <p>
              Configure a connection once. Give each model its own limits and
              capabilities.
            </p>
          </div>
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
        <Tabs
          items={["Built-in providers", "Configured providers"]}
          value={section}
          onChange={setSection}
        />
        {section === "Built-in providers" ? (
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
              {providers.rows.map((row) => (
                <button
                  key={text(row.id)}
                  className={id === row.id ? "selected" : ""}
                  onClick={() => select(text(row.id))}
                >
                  <Glyph name="plug" />
                  <span>
                    <strong>{text(record(row.definition).name)}</strong>
                    <small>
                      {records(record(row.definition).model_profiles).length}{" "}
                      models · {sourceLabel(row.source)}
                    </small>
                  </span>
                </button>
              ))}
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
                    <div>
                      <h2>{text(definition.name)}</h2>
                      <p>
                        {text(definition.protocol)} ·{" "}
                        {text(definition.base_url)}
                      </p>
                    </div>
                    <Badge>{sourceLabel(provider.source)}</Badge>
                    <Toggle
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
                      icon="sync"
                      iconOnly={false}
                      disabled={busy}
                      onClick={() =>
                        openAction({
                          operation: "migrateProviderScope",
                          options: { path: { provider_id: id } },
                          onSuccess: (row) => select(text(row.id)),
                        })
                      }
                    >
                      Change scope
                    </Button>
                    <OperationMenu
                      groups={["Providers"]}
                      scope={{ provider_id: id }}
                    />
                  </div>
                  <Tabs
                    items={["Models", "Connection", "Fallbacks", "Embeddings"]}
                    value={tab}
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
                          onSave={(model) => void saveModel(model)}
                          onCancel={() => setEditor(null)}
                          error={error}
                          busy={busy}
                        />
                      ) : (
                        <>
                          <div className="provider-model-toolbar">
                            <span>
                              {records(definition.model_profiles).length}{" "}
                              configured models
                            </span>
                            <div className="actions">
                              <Button
                                icon="search"
                                iconOnly={false}
                                disabled={
                                  busy || !supportsModelDiscovery(definition)
                                }
                                onClick={() =>
                                  void execute("discoverProviderModels")
                                }
                              >
                                Discover models
                              </Button>
                              <Button
                                primary
                                icon="plus"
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
                          {records(definition.model_profiles).map((model) => (
                            <article
                              className="configured-model"
                              key={text(model.name)}
                            >
                              <div className="configured-model-main">
                                <div>
                                  <strong>{text(model.name)}</strong>
                                  <details className="model-reference-details">
                                    <summary>Model reference</summary>
                                    <code data-no-i18n>
                                      {id}/{text(model.name)}
                                    </code>
                                  </details>
                                </div>
                                <Button
                                  icon="edit"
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
                              <Button
                                disabled={busy}
                                onClick={() =>
                                  void execute("testProvider", text(model.name))
                                }
                              >
                                Test this model
                              </Button>
                            </article>
                          ))}
                          {cachedModels.error && (
                            <p className="error-panel" role="alert">
                              {cachedModels.error.message}
                            </p>
                          )}
                          <LoadMore
                            operation="listProviderModels"
                            options={{ path: { provider_id: id } }}
                            data={cachedModels.data}
                          />
                          {candidates.length > 0 && (
                            <div className="discovery-results">
                              <h4>Discovered models</h4>
                              <p>
                                Discovery returns candidates. Configure limits
                                and capabilities before using a model.
                              </p>
                              {candidates
                                .filter(
                                  (candidate) =>
                                    !records(definition.model_profiles).some(
                                      (model) => model.name === candidate.name,
                                    ),
                                )
                                .map((candidate) => (
                                  <div
                                    key={text(candidate.name)}
                                    className="setting-row"
                                  >
                                    <code>{text(candidate.name)}</code>
                                    <Button
                                      icon="plus"
                                      iconOnly={false}
                                      onClick={() =>
                                        setEditor({
                                          model: {
                                            ...emptyModel(),
                                            name: text(candidate.name),
                                          },
                                          base: structuredClone(provider),
                                        })
                                      }
                                    >
                                      Configure model
                                    </Button>
                                  </div>
                                ))}
                            </div>
                          )}
                        </>
                      )
                    ) : tab === "Fallbacks" ? (
                      <FallbackEditor key={id} provider={provider} />
                    ) : (
                      <ProviderConnection
                        key={`${id}:${tab}`}
                        provider={provider}
                        embedding={tab === "Embeddings"}
                      />
                    )}{" "}
                    {tab === "Embeddings" && (
                      <Button
                        icon="plug"
                        disabled={busy || !definition.embedding_profile}
                        onClick={() => void execute("testProvider")}
                      >
                        Test connection
                      </Button>
                    )}
                    {job && (
                      <JobMonitor
                        key={job}
                        id={job}
                        onComplete={(result) => {
                          if (result.kind === "model_discovery") {
                            setDiscovered(records(result.models));
                            api.refresh("listProviderModels");
                          }
                        }}
                      />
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
