import { useEffect, useId, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { harnessLabel, harnessMode } from "../../../../../packages/client-core/shared/harness-mode";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { QueryError } from "./QueryError";
import { WorkspaceExecution } from "./WorkspaceExecution";
import { JointHistory } from "./JointHistory";
import { TaskControls } from "./TaskControls";
import { ReceivedInstructions } from "./ReceivedInstructions";
import { HandoffFileLink } from "./HandoffFileLink";
import { QueueCounts } from "./QueueCounts";

import { activityAppearance, activityLabels as labels } from "./work-item-activity";
import { TaskReports } from "./WorkspaceReports";

const dispatchReasons: Record<string, string> = {
  model_reference_required: "Choose a configured provider and model for this work item.",
  reasoning_effort_unsupported: "Choose a reasoning level supported by this work item's model.",
  receiver_settings_unclear:
    "The original instruction leaves this work item's model or permissions unclear. Review its settings.",
  receiver_tool_calling_required: "File delivery requires tool calling on the workspace model and its fallbacks.",
  receiver_vision_required: "The workspace model and its fallbacks need image input for this task.",
  receiver_image_format_unsupported: "Choose a workspace model and fallbacks that accept the original image format.",
  receiver_image_unavailable: "The original task's image is unavailable. Review it in its workspace conversation.",
  adoption_source_changed: "The selected execution is no longer available. Review the original task.",
  adoption_source_finished: "The task finished before handover. Select a task to continue.",
  source_receiver_mismatch: "The quoted request names a different workspace. Review its recipient.",
  required_source_route_denied:
    "The source does not authorize this model route.",
  source_dispatch_not_authorized:
    "These instructions were accepted for planning only. Start a new objective with dispatch enabled to run the task.",
  workspace_selection_changed:
    "The selected workspace changed. Confirm its identity in a new plan.",
  session_destination_changed: "The selected session changed or is unavailable. Choose the session again.",
  source_revision_changed:
    "The original instruction no longer matches its recorded revision.",
  dispatch_preparation_failed:
    "The workspace could not be prepared for this task.",
  continuation_files_changed: "Workspace files changed after the checkpoint. Review the changes before continuing.",
  control_changed: "The work item changed while the checkpoint was being checked.",
  checkpoint_unavailable: "This execution has no confirmed checkpoint available for continuation.",
  run_limit_unverified: "The original permission record needs review.",
};

function Dependencies({ id, goal }: { id: string; goal: string }) {
  const page = useCoordinationPage(
    "listHyperTaskDependencies",
    { objective_id: goal },
    { task_id: id },
  );
  return (
    <Localized>
      <div className="hyper-prerequisites">
        <strong>Required deliveries</strong>
        <PageMessage page={page} empty="No prerequisites." />
        {page.rows.map((edge) => (
          <div key={text(edge.id)}>
            <span data-no-i18n>{text(edge.required_result)}</span>
            <small>
              <span data-no-i18n>{text(edge.upstream_outcome)}</span>
              {" · "}
              <span>
                {edge.state === "awaiting_workspace"
                  ? "Upstream workspace not chosen"
                  : edge.state === "available"
                    ? "File ready to read"
                    : edge.state === "read"
                      ? "File read by recipient"
                      : edge.state === "review_required"
                        ? "File access requires review"
                        : "Awaiting its delivery receipt"}
              </span>
            </small>
            {record(edge.handoff).id && (edge.state === "available" || edge.state === "read") ? (
              <HandoffFileLink key={text(record(edge.handoff).id)}
                task={id} goal={goal} handoff={record(edge.handoff)} />
            ) : null}
          </div>
        ))}
        <Pager page={page} />
      </div>
    </Localized>
  );
}

export function TaskDetail({ row, goal, focused = false }: { row: RecordValue; goal: string; focused?: boolean }) {
  const client = useClient();
  const t = useTranslation();
  const { api } = client;
  const id = text(row.id);
  const options = { path: { task_id: id }, query: { objective_id: goal } };
  const info = useQuery("getHyperTask", options);
  const key = api.key("getHyperTask", options);
  useEffect(() => () => api.evict("getHyperTask", options), [api, key]);
  if (info.error)
    return <QueryError message={info.error.message} retry={info.reload} />;
  if (!info.loaded)
    return (
      <Localized>
        <p className="hyper-muted">Loading…</p>
      </Localized>
    );
  const preferences = record(info.row.requested_settings);
  const linked = !!info.row.session_id && !!info.row.workspace_id;
  const strategy = record(info.row.execution).verification_strategy;
  const mode = harnessMode(record(info.row.execution).harness_mode);
  return (
    <Localized>
      <div className="hyper-task-detail">
        {focused && !!info.row.activity && <p className="hyper-focused-activity">
          <Glyph name={activityAppearance(text(info.row.activity)).icon} size={14} />
          {t(labels[text(info.row.activity)] || "Source unavailable")}</p>}
        {info.row.dispatch_reason ? (
          <p className="hyper-task-notice" title={text(info.row.dispatch_reason)}>
            <Glyph name="warning" size={15} />
            {dispatchReasons[text(info.row.dispatch_reason)] ??
              text(info.row.dispatch_reason)}
          </p>
        ) : null}
        {linked && <WorkspaceExecution task={info.row} />}
        {linked && (
          <section className="hyper-task-records" aria-label={t("Workspace records")}>
            <div className="hyper-records-heading">
              <strong>{t("Workspace records")}</strong>
              <button type="button" className="text-button" onClick={() => {
                client.selectWorkspace(text(info.row.workspace_id));
                client.selectSession(text(info.row.session_id));
              }}>
                {t("Open workspace conversation")}<Glyph name="right" size={13} />
              </button>
            </div>
            <div className="hyper-records-links">
              <ReceivedInstructions task={info.row} initiallyOpen={focused} />
              <TaskReports task={info.row} />
            </div>
          </section>
        )}
        {number(info.row.dependency_count ?? row.dependency_count) > 0 && (
          <><Dependencies
            key={String(info.row.input_revision) + ":" + number(info.row.dependency_revision)}
            id={id}
            goal={goal}
          /><JointHistory goal={goal} task={info.row} initiallyOpen={focused} /></>
        )}
        <details className="hyper-work-settings" open={!focused && (!linked || !!info.row.dispatch_reason)}>
          <summary>
            <Glyph name="settings" size={15} />{t("Execution settings and controls")}
            <Glyph name="chevron" size={13} />
          </summary>
          <div className="hyper-work-settings-body">
            <dl className="hyper-work-metadata">
              <dt>Source revision</dt><dd>{number(info.row.input_revision)}</dd>
              {mode && <><dt>{t("Workspace task mode")}</dt><dd>{t(harnessLabel(mode))}</dd></>}
              {!!strategy && <><dt>Verification strategy</dt><dd>{strategy === "goal" ? "Goal" : "Standard"}</dd></>}
              {!info.row.settings_revision && !!preferences.model_ref && <>
                <dt>Requested model</dt><dd data-no-i18n>{text(preferences.model_ref)}</dd>
              </>}
              {!info.row.settings_revision && !!preferences.permission_level && <>
                <dt>Requested permission</dt><dd>{text(preferences.permission_level)}</dd>
              </>}
            </dl>
            {!!info.row.management_state && <TaskControls key={id} task={info.row} />}
          </div>
        </details>
      </div>
    </Localized>
  );
}

function Items({ goal, state, total, filter }: {
  goal: string; state: string; total: number; filter: (value: string) => void;
}) {
  const page = useCoordinationPage("listHyperTasks", {
    objective_id: goal,
    ...(state && { activity: state }),
  });
  const [expanded, setExpanded] = useState("");
  const prefix = useId();
  const t = useTranslation();
  const complete = !page.previous && !page.next && total === page.rows.length;
  return (
    <div className="hyper-task-list">
      <PageMessage page={page} empty="No work items match this view." />
      {!state && !page.error && page.loaded && (page.rows.length > 0 || total > 0) &&
        <QueueCounts rows={page.rows} complete={complete} goal={goal} filter={filter} />}
      {page.rows.map((row) => {
        const id = text(row.id),
          open = id === expanded,
          state = text(row.activity) || text(row.state);
        const appearance = activityAppearance(state);
        return (
          <article key={id} className="hyper-card hyper-work-card" aria-labelledby={prefix + id + "-title"}>
            <button
              type="button"
              className="hyper-task-row"
              data-tone={appearance.tone}
              aria-expanded={open}
              aria-controls={open ? prefix + id : undefined}
              onClick={() => setExpanded(open ? "" : id)}
            >
              {!!row.workspace_name && (
                <span className="hyper-task-workspace">
                  <Glyph name="folder" size={14} /><span data-no-i18n>{text(row.workspace_name)}</span>
                </span>
              )}
              <span className="hyper-task-name">
                <strong id={prefix + id + "-title"} data-no-i18n>{text(row.outcome)}</strong>
                {row.priority === "urgent" && ["ready", "waiting_capacity", "waiting_dependency", "waiting_session"]
                  .includes(state) && (
                  <span className="hyper-priority-mark" role="img"
                    aria-label={t("Prioritized")} title={t("Prioritized")}>
                    <Glyph name="priority" weight="fill" size={13} />
                  </span>
                )}
              </span>
              <span className="hyper-task-status">
                <Glyph name={appearance.icon} size={13} className={appearance.busy ? "hyper-spinning" : undefined} />
                {t(labels[state] || state)}
              </span>
              <Glyph name={open ? "caret" : "chevron"} size={13} className="hyper-row-chevron" />
            </button>
            {open && (
              <div id={prefix + id}>
                <TaskDetail row={row} goal={goal} />
              </div>
            )}
          </article>
        );
      })}
      <Pager page={page} />
    </div>
  );
}

export function WorkItemQueue({
  goal,
  revision,
  total,
}: {
  goal: string;
  revision: number;
  total: number;
}) {
  const t = useTranslation();
  const [state, setState] = useState("");
  return (
    <section className="hyper-queue" aria-label={t("Workspace queue")}>
      <div className="hyper-queue-title">
        <strong>{t("Workspace queue")}</strong>
        <MenuSelect
          label="Filter work items"
          icon="checklist"
          value={state}
          options={[
            { value: "", label: t("All work items") },
            ...Object.entries(labels).map(([value, label]) => ({
              value,
              label: t(label),
            })),
          ]}
          panelWidth={215}
          onChange={setState}
        />
      </div>
      <Items
        key={JSON.stringify([goal, state, revision])}
        goal={goal}
        state={state}
        total={total}
        filter={setState}
      />
    </section>
  );
}
