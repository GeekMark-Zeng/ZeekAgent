import { useEffect, useRef, useState } from "react";
import { stringify } from "yaml";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { serviceScope } from "../../../../../packages/client-core/service-scope";
import {
  record,
  records,
  text,
  nameOf,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { schemas } from "../../../../../packages/client-sdk/generated/schemas";
import {
  defaultValue,
  resolveSchema,
} from "../../../../../packages/client-core/settings/schema-values";
import { Badge, Button, Glyph, Tabs } from "../../../../../packages/design-system/ui";
import { OperationMenu } from "../shared/OperationMenu";
import { SchemaFields } from "../shared/SchemaFields";
import { SchemaSelect } from "../shared/SchemaSelect";
import { DataView } from "../shared/DataView";
import { JobMonitor } from "../shared/JobMonitor";
import { Localized } from "../../../../../packages/design-system/i18n";
import { ResizableInspector } from "../shared/ResizableInspector";
import { renameNode } from "./rename-node";
import { NodeInspector } from "./NodeInspector";
import { WorkflowCanvas } from "./WorkflowCanvas";
import { readWorkflowDraft, workflowDraftKey, WorkflowDraftRecovery } from "./WorkflowDraftRecovery";
import { WorkflowDebugger, type Decorations } from "./WorkflowDebugger";
import {
  newDocument,
  newNode,
  nodeKinds,
  removeNode,
  type NodeKind,
} from "./workflow-model";

export function WorkflowPage() {
  const client = useClient();
  const scope = serviceScope(client);
  return <WorkspaceWorkflows key={JSON.stringify([scope, client.workspaceId])} scope={scope} />;
}

function WorkspaceWorkflows({ scope }: { scope: string }) {
  const { workspaceId, selectedSessionId, openAction, api, notice } = useClient();
  const list = useQuery("listWorkflows", {
    query: workspaceId ? { workspace_id: workspaceId } : {},
  });
  const [selected, setSelected] = useState("");
  const [all, setAll] = useState<RecordValue[] | null>(null);
  const rows = all || list.rows;
  return (
    <Localized>
      <section className="workflow-page">
        <header className="workflow-heading">
          <h1>Workflows</h1>
          <div className="workflow-picker">
            <SchemaSelect
              label="Workflow"
              value={selected}
              onChange={setSelected}
              options={[
                { value: "", label: "Choose workflow" },
                ...(selected.startsWith("new:")
                  ? [{ value: selected, label: "New workflow" }]
                  : []),
                ...rows.map((row) => ({
                  value: text(row.id),
                  label: nameOf(row),
                })),
              ]}
            />
            {!!list.row.next_cursor && (
              <Button
                icon="down"
                onClick={() =>
                  void api
                    .list("listWorkflows", {
                      query: workspaceId ? { workspace_id: workspaceId } : {},
                    })
                    .then(setAll)
                    .catch((error) => notice(error.message))
                }
              >
                Load all workflows
              </Button>
            )}
            {list.error && (
              <span className="error-text">{list.error.message}</span>
            )}
            <WorkflowDraftRecovery scope={scope} workspace={workspaceId} open={setSelected} />
          </div>
          <div className="actions">
            <OperationMenu
              groups={["Workflows", "Debug"]}
              scope={{ workflow_id: selected, session_id: selectedSessionId }}
            />
            <Button
              icon="plus"
              className="workflow-create"
              aria-label="New workflow"
              title="New workflow"
              onClick={() => setSelected(`new:${crypto.randomUUID()}`)}
            >
              <span>New workflow</span>
            </Button>
            <Button
              icon="copy"
              onClick={() =>
                openAction({
                  operation: "convertWorkflow",
                  initial: {
                    source: "conversation",
                    target: "graph",
                    session_id: selectedSessionId,
                  },
                })
              }
            >
              From session
            </Button>
          </div>
        </header>
        <WorkflowEditor
          key={selected}
          id={selected}
          storageKey={workflowDraftKey(scope, workspaceId, selected)}
          onSaved={setSelected}
        />
      </section>
    </Localized>
  );
}
function WorkflowEditor({
  id,
  storageKey,
  onSaved,
}: {
  id: string;
  storageKey: string;
  onSaved: (id: string) => void;
}) {
  const { api, workspaceId, selectedSessionId, openAction, notice } =
    useClient();
  const saved = !!id && !id.startsWith("new:");
  const workflow = useQuery(
    "getWorkflow",
    { path: { workflow_id: id } },
    saved,
  );
  const versions = useQuery(
    "listWorkflowVersions",
    { path: { workflow_id: id } },
    saved,
  );
  const capabilities = useQuery("getCapabilities");
  const [versionId, setVersionId] = useState("");
  const loadedVersion = useQuery(
    "getWorkflowVersion",
    {
      path: {
        workflow_id: id,
        version_id: versionId || text(workflow.row.current_version_id),
      },
    },
    saved && !!(versionId || workflow.row.current_version_id),
  );
  const [draft] = useState(() => readWorkflowDraft(storageKey));
  const [document, setDocument] = useState<RecordValue | null>(() => draft?.document ?? (saved ? null : newDocument()));
  const [baseVersion, setBaseVersion] = useState(draft?.baseVersion);
  const [selected, setSelected] = useState("start");
  const [tab, setTab] = useState("Canvas");
  const [yaml, setYaml] = useState("");
  const [diagnostics, setDiagnostics] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [jobId, setJobId] = useState("");
  const [runId, setRunId] = useState(
    () => localStorage.getItem(`${storageKey}:run`) || "",
  );
  useEffect(() => {
    if (runId) localStorage.setItem(`${storageKey}:run`, runId);
  }, [storageKey, runId]);
  const [decorations, setDecorations] = useState<Decorations>({
    statuses: {},
    breakpoints: [],
  });
  const inspector = useRef<HTMLElement>(null);
  useEffect(() => {
    if (baseVersion === undefined && typeof workflow.row.version === "number")
      setBaseVersion(workflow.row.version);
    if (document) return;
    const source = record(
      loadedVersion.row.document || workflow.row.template_document,
    );
    if (source.schema_version === "zeek.workflow/1")
      setDocument(structuredClone(source));
  }, [workflow.data, loadedVersion.data]);
  useEffect(() => {
    if (document)
      localStorage.setItem(
        storageKey,
        JSON.stringify({ document, baseVersion }),
      );
  }, [document, storageKey, baseVersion]);
  const update = (next: RecordValue) => {
    setDocument(next);
    setDiagnostics(undefined);
  };
  const source = () =>
    tab === "YAML" ? { format: "yaml", yaml } : { format: "json", document };
  const work = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (error) {
      setDiagnostics({
        error: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setBusy(false);
    }
  };
  const validate = () =>
    work(async () => {
      setDiagnostics(
        (
          await api.mutate("validateWorkflow", {
            body: { source: source(), workspace_id: workspaceId || null },
          })
        ).data,
      );
    });
  const convert = () =>
    work(async () => {
      const response = record(
        (
          await api.mutate("convertWorkflow", {
            body: { source: "yaml", target: "graph", yaml },
          })
        ).data,
      );
      const draft = record(response.draft),
        next = record(response.document || draft.document);
      if (response.job_id) {
        setJobId(text(response.job_id));
        return;
      }
      if (next.schema_version !== "zeek.workflow/1")
        throw new Error("The service did not return a workflow document.");
      update(next);
      setTab("Canvas");
      setDiagnostics(response.diagnostics);
    });
  const save = () => {
    if (!document) return;
    const invalid = [
      ...(inspector.current?.querySelectorAll<
        HTMLInputElement | HTMLTextAreaElement
      >("input,textarea") || []),
    ].find((field) => !field.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    if (saved) {
      openAction({
        operation: "createWorkflowVersion",
        options: {
          path: { workflow_id: id },
          headers: versionHeaders({ version: baseVersion }),
        },
        initial: { source: source() },
        onSuccess: (data) => {
          localStorage.removeItem(storageKey);
          if (record(data.document).schema_version === "zeek.workflow/1")
            setDocument(record(data.document));
          setBaseVersion(undefined);
          setVersionId(text(data.id));
          notice("Immutable version saved.");
        },
      });
    } else if (tab === "YAML") void convert();
    else
      openAction({
        operation: "createWorkflow",
        initial: {
          name: text(record(document.display).name, "Untitled workflow"),
          write_scope: workspaceId
            ? { scope: "workspace", workspace_id: workspaceId }
            : { scope: "user" },
          document,
          enabled: true,
        },
        onSuccess: (data) => {
          localStorage.removeItem(storageKey);
          onSaved(text(data.id));
        },
      });
  };
  const run = (debug: boolean) =>
    openAction({
      operation: "runWorkflow",
      options: { path: { workflow_id: id } },
      initial: {
        version_id: versionId || text(workflow.row.current_version_id),
        session_id: selectedSessionId,
        input: defaultValue(record(document).input_schema),
        debug,
        busy_action: "queue",
      },
      onSuccess: (data) => setRunId(text(data.run_id)),
    });
  const current = record(record(document).nodes),
    active = record(current[selected]);
  const available = Array.isArray(capabilities.row.workflow_node_types)
    ? capabilities.row.workflow_node_types
    : [];
  const documentSchema = resolveSchema(schemas.WorkflowDocument);
  const metadataSchema = {
    ...documentSchema,
    properties: Object.fromEntries(
      Object.entries(record(documentSchema.properties)).filter(
        ([key]) => !["nodes", "edges"].includes(key),
      ),
    ),
    required: ((documentSchema.required as string[]) || []).filter(
      (key) => !["nodes", "edges"].includes(key),
    ),
  };
  return (
    <Localized>
      <div className="workflow-top">
        {saved && (
          <Button
            icon="settings"
            onClick={() =>
              openAction({
                operation: "patchWorkflow",
                options: {
                  path: { workflow_id: id },
                  headers: versionHeaders(workflow.row),
                },
                initial: { enabled: !workflow.row.enabled },
              })
            }
          >
            {workflow.row.enabled ? "Disable workflow" : "Enable workflow"}
          </Button>
        )}
        <input
          aria-label="Workflow name"
          value={text(
            record(document?.display).name,
            nameOf(workflow.row) || "Untitled workflow",
          )}
          onChange={(event) =>
            document &&
            update({
              ...document,
              display: {
                ...record(document.display),
                name: event.target.value,
              },
            })
          }
        />
        {versionId && <Badge>Draft</Badge>}
        <SchemaSelect
          label="Workflow version"
          value={versionId}
          onChange={(next) => {
            setVersionId(next);
            if (next)
              void work(async () => {
                const row = record(
                  await api.read("getWorkflowVersion", {
                    path: { workflow_id: id, version_id: next },
                  }),
                );
                update(record(row.document));
                setTab("Canvas");
              });
          }}
          options={[
            { value: "", label: "Current draft" },
            ...versions.rows.map((version) => ({
              value: text(version.id),
              label: text(record(version.document).version) || text(version.id),
            })),
          ]}
        />
        <div className="actions">
          <Button
            icon="success"
            disabled={busy || !document}
            onClick={() => void validate()}
          >
            Validate
          </Button>
          <Button
            icon="save"
            disabled={
              busy ||
              !document ||
              (saved && record(workflow.row.source).writable === false)
            }
            onClick={save}
          >
            Save version
          </Button>
          <Button
            icon="play"
            disabled={
              !saved || !workflow.row.current_version_id || !workflow.row.enabled
            }
            onClick={() => run(false)}
          >
            Run workflow
          </Button>
          <Button
            primary
            icon="bug"
            disabled={
              !saved || !workflow.row.current_version_id || !workflow.row.enabled
            }
            onClick={() => run(true)}
          >
            Debug run
          </Button>
        </div>
      </div>
      <div className="workflow-tabs">
        <Tabs
          items={["Canvas", "YAML", "Document"]}
          value={tab}
          onChange={(value) => {
            if (value === "YAML") setYaml(stringify(document));
            setTab(value);
          }}
        />
        {document && tab === "Canvas" && (
          <div className="node-palette">
            <Glyph name="plus" size={15} />
            {Object.entries(nodeKinds).map(([key, kind]) => (
              <button
                key={key}
                aria-label={kind.label}
                data-tooltip={kind.label}
                disabled={!available.includes(key)}
                onClick={() => {
                  const nodeId = `${key}_${crypto.randomUUID().slice(0, 8)}`;
                  update({
                    ...document,
                    nodes: {
                      ...current,
                      [nodeId]: newNode(key as NodeKind),
                    },
                  });
                  setSelected(nodeId);
                }}
              >
                <Glyph name={kind.icon} size={15} />
                <span>{kind.label}</span>
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="workflow-layout">
        <div className="workflow-canvas">
          {document &&
            (tab === "Canvas" ? (
              <>
                <span className="workflow-gesture-hint">
                  Drag nodes · Connect handles · Select a line to delete it
                </span>
                <WorkflowCanvas
                  document={document}
                  onChange={update}
                  selected={selected}
                  onSelect={setSelected}
                  statuses={decorations.statuses}
                  breakpoints={decorations.breakpoints}
                />
              </>
            ) : tab === "YAML" ? (
              <div className="yaml-editor">
                <textarea
                  aria-label="Workflow YAML"
                  spellCheck={false}
                  value={yaml}
                  onChange={(event) => setYaml(event.target.value)}
                />
                <div className="actions">
                  <Button
                    primary
                    disabled={busy}
                    onClick={() => void convert()}
                  >
                    Apply YAML to canvas
                  </Button>
                </div>
              </div>
            ) : (
              <div className="workflow-document">
                <SchemaFields
                  key={text(document.id)}
                  schema={metadataSchema}
                  value={document}
                  onChange={(value) =>
                    update({
                      ...record(value),
                      nodes: current,
                      edges: document.edges,
                    })
                  }
                  label="Workflow document"
                />
              </div>
            ))}
        </div>
        <ResizableInspector ref={inspector}>
          <NodeInspector
            key={selected}
            id={selected}
            node={active}
            isEntry={document?.entry === selected}
            onChange={(value) =>
              document &&
              update({ ...document, nodes: { ...current, [selected]: value } })
            }
            onRename={(nextId) => {
              if (document) {
                update(renameNode(document, selected, nextId));
                setSelected(nextId);
              }
            }}
            onSetEntry={() =>
              document && update({ ...document, entry: selected })
            }
            onRemove={() => {
              if (document) update(removeNode(document, selected));
              setSelected("");
            }}
          />
        </ResizableInspector>
      </div>
      {diagnostics !== undefined && (
        <div className="workflow-diagnostics">
          <DataView value={diagnostics} />
        </div>
      )}
      {jobId && (
        <JobMonitor
          id={jobId}
          onComplete={(result) => {
            const next = record(record(result.draft).document);
            if (next.schema_version === "zeek.workflow/1") update(next);
          }}
        />
      )}
      <WorkflowDebugger
        key={runId}
        runId={runId}
        onDecorations={setDecorations}
      />
      {saved && (
        <details className="workflow-diagnostics">
          <summary>Version and source details</summary>
          <DataView value={loadedVersion.data || workflow.data} />
          <OperationMenu
            groups={["Workflows"]}
            scope={{
              workflow_id: id,
              version_id: versionId || text(workflow.row.current_version_id),
            }}
          />
        </details>
      )}
    </Localized>
  );
}
