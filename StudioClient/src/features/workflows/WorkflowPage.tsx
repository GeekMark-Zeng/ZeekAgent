import { useEffect, useRef, useState } from "react";
import { stringify } from "yaml";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  text,
  nameOf,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { schemas } from "../../contracts/schemas";
import {
  defaultValue,
  resolveSchema,
  validateBody,
} from "../../contracts/schema-tools";
import { Badge, Button, Field, Glyph, SectionTitle, Tabs } from "../../ui";
import { OperationMenu } from "../shared/OperationMenu";
import { SchemaFields } from "../shared/SchemaFields";
import { DataView } from "../shared/DataView";
import { JobMonitor } from "../shared/JobMonitor";
import { Localized } from "../../i18n";
import { WorkflowCanvas } from "./WorkflowCanvas";
import { WorkflowDebugger, type Decorations } from "./WorkflowDebugger";
import {
  newDocument,
  newNode,
  nodeKinds,
  removeNode,
  type NodeKind,
} from "./workflow-model";

export function WorkflowPage() {
  const { workspaceId, selectedSessionId, openAction } = useClient();
  const list = useQuery("listWorkflows", {
    query: workspaceId ? { workspace_id: workspaceId } : {},
  });
  const [selected, setSelected] = useState("");
  const [all, setAll] = useState<RecordValue[] | null>(null);
  const { api, notice } = useClient();
  const rows = all || list.rows;
  return (
    <Localized>
      <section className="workflow-page">
        <SectionTitle
          eyebrow="AUTOMATE WITH INTENT"
          title="Workflows"
          description="Compose a repeatable process. Inspect every step."
          actions={
            <>
              <OperationMenu
                groups={["Workflows", "Debug"]}
                scope={{ workflow_id: selected, session_id: selectedSessionId }}
              />
              <Button
                icon="plus"
                onClick={() => setSelected(`new:${crypto.randomUUID()}`)}
              >
                New workflow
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
                From conversation
              </Button>
            </>
          }
        />
        <div className="workflow-picker">
          <select
            aria-label="Workflow"
            value={selected}
            onChange={(event) => setSelected(event.target.value)}
          >
            <option value="">Choose workflow</option>
            {selected.startsWith("new:") && (
              <option value={selected}>New workflow</option>
            )}
            {rows.map((row) => (
              <option key={text(row.id)} value={text(row.id)}>
                {nameOf(row)}
              </option>
            ))}
          </select>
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
        </div>
        <WorkflowEditor
          key={`${workspaceId}:${selected}`}
          id={selected}
          onSaved={setSelected}
        />
      </section>
    </Localized>
  );
}
function WorkflowEditor({
  id,
  onSaved,
}: {
  id: string;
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
  const storageKey = `zeek-studio-workflow:${workspaceId}:${id || "draft"}`;
  const [document, setDocument] = useState<RecordValue | null>(() => {
    try {
      const draft = JSON.parse(localStorage.getItem(storageKey) || "null");
      if (record(record(draft).document).schema_version === "zeek.workflow/1")
        return record(draft).document as RecordValue;
    } catch {}
    return saved ? null : newDocument();
  });
  const [baseVersion, setBaseVersion] = useState<number | undefined>(() => {
    try {
      const version = record(
        JSON.parse(localStorage.getItem(storageKey) || "null"),
      ).baseVersion;
      return typeof version === "number" ? version : undefined;
    } catch {
      return undefined;
    }
  });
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
  const kind = nodeKinds[text(active.type) as NodeKind];
  const nodeSchema = resolveSchema(kind ? schemas[kind.schema] : {});
  const primaryNodeFields = [
    "prompt",
    "agent_ref",
    "model_ref",
    "server_ref",
    "tool_name",
    "workflow_ref",
    "workflow_digest",
    "permission",
    "on_error",
  ];
  const nodeEditorSchema = {
    ...nodeSchema,
    properties: Object.fromEntries(
      Object.entries(record(nodeSchema.properties)).sort(([left], [right]) => {
        const order = (key: string) =>
          primaryNodeFields.includes(key)
            ? primaryNodeFields.indexOf(key)
            : primaryNodeFields.length;
        return order(left) - order(right);
      }),
    ),
  };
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
    <>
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
        <Badge>Draft</Badge>
        <select
          aria-label="Workflow version"
          value={versionId}
          onChange={(event) => {
            const next = event.target.value;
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
        >
          <option value="">Current draft</option>
          {versions.rows.map((version) => (
            <option key={text(version.id)} value={text(version.id)}>
              {text(record(version.document).version) || text(version.id)}
            </option>
          ))}
        </select>
        <div className="spacer" />
        <Button disabled={busy || !document} onClick={() => void validate()}>
          Validate
        </Button>
        <Button
          icon="check"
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
          icon="play"
          disabled={
            !saved || !workflow.row.current_version_id || !workflow.row.enabled
          }
          onClick={() => run(true)}
        >
          Debug run
        </Button>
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
        <span className="muted small">
          Drag nodes · Connect handles · Delete selected edges
        </span>
      </div>
      <div className="workflow-layout">
        <div className="workflow-canvas">
          {document &&
            (tab === "Canvas" ? (
              <>
                <div className="node-palette">
                  {Object.entries(nodeKinds).map(([key, kind]) => (
                    <button
                      key={key}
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
                      {kind.label}
                      <Glyph name="plus" size={12} />
                    </button>
                  ))}
                </div>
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
        <aside className="node-inspector" ref={inspector}>
          <div className="eyebrow">NODE PROPERTIES</div>
          {kind && document ? (
            <>
              <h3>
                <Glyph name={kind.icon} />
                {kind.label}
              </h3>
              <Field label="Node ID">
                <input value={selected} readOnly />
              </Field>
              <Button
                icon="play"
                onClick={() => update({ ...document, entry: selected })}
                disabled={document.entry === selected}
              >
                Set entry node
              </Button>
              <SchemaFields
                key={selected}
                schema={nodeEditorSchema}
                value={active}
                onChange={(value) =>
                  update({
                    ...document,
                    nodes: { ...current, [selected]: value },
                  })
                }
                label="Node configuration"
              />
              <Button
                icon="trash"
                danger
                onClick={() => {
                  update(removeNode(document, selected));
                  setSelected("");
                }}
              >
                Remove node
              </Button>
            </>
          ) : (
            <p className="muted">Select a node to edit its properties.</p>
          )}
          <div className="inline-notice">
            <Glyph name="shield" />
            <span>
              V1 supports five node types. Permissions cannot exceed the parent
              workflow.
            </span>
          </div>
        </aside>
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
    </>
  );
}
