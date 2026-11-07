import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Button, IconButton } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { JobMonitor } from "../shared/JobMonitor";
import { useModalFocus } from "../shared/use-modal-focus";
import {
  emptyModel,
  replaceProfile,
  type ModelProfile,
} from "./model-profiles";
import { providerDefinitionIssues } from "./provider-definition";
import { ModelDiscoveryList } from "./ModelDiscoveryList";
import { DiscoveredModelEditor } from "./DiscoveredModelEditor";
import "./model-discovery.css";

function discoveredProfile(candidate: RecordValue): ModelProfile {
  const value = { ...emptyModel(), name: text(candidate.name) };
  for (const key of [
    "vision",
    "tool_calling",
    "structured_output",
    "reasoning",
  ] as const)
    if (typeof candidate[key] === "boolean") value[key] = candidate[key];
  if (
    typeof candidate.max_input_tokens === "number" &&
    candidate.max_input_tokens > 0
  ) {
    value.context_window_tokens = candidate.max_input_tokens;
    value.context_window_kind = "input";
  }
  if (
    typeof candidate.max_output_tokens === "number" &&
    candidate.max_output_tokens > 0
  )
    value.max_output_tokens = candidate.max_output_tokens;
  if (Array.isArray(candidate.image_media_types))
    value.image_media_types = candidate.image_media_types.filter(
      (item): item is string => typeof item === "string",
    );
  return value;
}

export function ModelDiscovery({
  provider,
  disabled = false,
}: {
  provider: RecordValue;
  disabled?: boolean;
}) {
  const { api, connected, endpoint } = useClient();
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const [job, setJob] = useState("");
  const [models, setModels] = useState<RecordValue[] | null>(null);
  const [selected, setSelected] = useState(new Set<string>());
  const [drafts, setDrafts] = useState<ModelProfile[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const pending = useRef(false);
  const publishedJob = useRef("");
  const generation = useRef(0);
  const base = useRef(provider);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    generation.current++;
    setOpen(false);
    setJob("");
    setModels(null);
    setLoading(false);
    setBusy(false);
    pending.current = false;
    return () => {
      generation.current++;
    };
  }, [api, endpoint, provider.id]);
  const close = () => {
    if (!busy) setOpen(false);
  };
  useModalFocus(panel, close, open);
  const discover = async () => {
    if (pending.current || !connected) return;
    pending.current = true;
    const version = generation.current;
    setLoading(true);
    setError("");
    setModels(null);
    setSelected(new Set());
    setJob("");
    try {
      const response = await api.mutate("discoverProviderModels", {
        path: { provider_id: text(provider.id) },
        body: {},
      });
      if (version === generation.current)
        setJob(text(record(response.data).job_id));
    } catch (error) {
      if (version === generation.current)
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      if (version === generation.current) {
        pending.current = false;
        setLoading(false);
      }
    }
  };
  const show = () => {
    base.current = structuredClone(provider);
    setOpen(true);
    setSelected(new Set());
    setDrafts(null);
    setError("");
    if (!job && models === null) void loadCatalog();
  };
  const loadCatalog = async () => {
    if (pending.current || !connected) return;
    pending.current = true;
    setLoading(true);
    const version = generation.current;
    try {
      const options = { path: { provider_id: text(provider.id) } };
      const page = record(await api.read("listProviderModels", options));
      const rows = page.next_cursor
        ? await api.list("listProviderModels", options)
        : records(page.items);
      if (version !== generation.current) return;
      const candidates = rows.filter((model) => model.kind === "discovered");
      if (candidates.length) setModels(candidates);
      else {
        pending.current = false;
        await discover();
      }
    } catch (error) {
      if (version === generation.current)
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      if (version === generation.current) {
        pending.current = false;
        setLoading(false);
      }
    }
  };
  const save = async () => {
    if (
      !drafts ||
      busy ||
      !connected ||
      record(base.current.source).writable === false
    )
      return;
    setBusy(true);
    setError("");
    const version = generation.current;
    try {
      const definition = drafts.reduce(
        (value, model) => replaceProfile(value, model),
        record(base.current.definition),
      );
      const issues = providerDefinitionIssues(definition);
      if (issues.length) throw new Error(issues.join("\n"));
      await api.mutate("patchProvider", {
        path: { provider_id: text(base.current.id) },
        headers: versionHeaders(base.current),
        body: { definition },
      });
      if (version !== generation.current) return;
      api.refresh("listProviders");
      api.refresh("getProvider");
      api.refresh("listProviderModels");
      setOpen(false);
    } catch (error) {
      if (version === generation.current)
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      if (version === generation.current) setBusy(false);
    }
  };
  const configured = new Set(
    records(record(base.current.definition).model_profiles).map((model) =>
      text(model.name),
    ),
  );
  return (
    <>
      <Button
        icon="search"
        iconOnly={false}
        disabled={disabled || !connected || !provider.id || !provider.version}
        onClick={show}
      >
        Discover models
      </Button>
      {open &&
        createPortal(
          <Localized>
            <div
              className="modal-backdrop"
              onMouseDown={(event) => {
                if (event.target === event.currentTarget) close();
              }}
            >
              <section
                ref={panel}
                className="modal model-discovery-dialog"
                role="dialog"
                aria-modal="true"
                aria-label="Discover models"
              >
                <header>
                  <div>
                    <h2>Discover models</h2>
                    <p data-no-i18n>
                      {text(record(base.current.definition).name)}
                    </p>
                  </div>
                  <IconButton
                    icon="close"
                    label="Close dialog"
                    disabled={busy}
                    onClick={close}
                  />
                </header>
                {drafts ? (
                  <DiscoveredModelEditor
                    models={drafts}
                    onChange={setDrafts}
                    onSave={() => void save()}
                    onBack={() => {
                      setDrafts(null);
                      setError("");
                    }}
                    busy={busy || !connected}
                    error={error}
                  />
                ) : (
                  <>
                    <div className="modal-body model-discovery-body">
                      {job && (
                        <JobMonitor
                          key={job}
                          id={job}
                          compact
                          onComplete={(result) => {
                            if (result.kind === "model_discovery") {
                              setModels(records(result.models));
                              if (publishedJob.current !== job) {
                                publishedJob.current = job;
                                void api
                                  .read(
                                    "listProviderModels",
                                    {
                                      path: { provider_id: text(provider.id) },
                                    },
                                    true,
                                  )
                                  .catch(() => {});
                              }
                            }
                          }}
                        />
                      )}
                      {loading && (
                        <p className="muted" role="status">
                          Discovering models…
                        </p>
                      )}
                      {error && (
                        <p className="error-panel" role="alert">
                          {error}
                        </p>
                      )}
                      {models && (
                        <>
                          <ModelDiscoveryList
                            models={models}
                            configured={configured}
                            selected={selected}
                            onSelect={setSelected}
                          />
                          {!job && (
                            <p className="muted small">
                              Saved model catalog. Refresh to fetch the
                              provider's current list.
                            </p>
                          )}
                        </>
                      )}
                      <p className="muted small">
                        Discovery returns candidates. Configure limits and
                        capabilities before using a model.
                      </p>
                    </div>
                    <footer>
                      <span className="muted small">
                        {t("{count} selected").replace(
                          "{count}",
                          String(selected.size),
                        )}
                      </span>
                      {(models || error) && (
                        <Button
                          disabled={loading || !connected}
                          onClick={() => void discover()}
                        >
                          Refresh models
                        </Button>
                      )}
                      <Button
                        primary
                        disabled={
                          !selected.size ||
                          !models ||
                          !connected ||
                          record(base.current.source).writable === false
                        }
                        onClick={() =>
                          setDrafts(
                            [...selected].flatMap((name) => {
                              const candidate = models?.find(
                                (model) => model.name === name,
                              );
                              return candidate
                                ? [discoveredProfile(candidate)]
                                : [];
                            }),
                          )
                        }
                      >
                        Configure selected models
                      </Button>
                    </footer>
                  </>
                )}
              </section>
            </div>
          </Localized>,
          document.body,
        )}
    </>
  );
}
