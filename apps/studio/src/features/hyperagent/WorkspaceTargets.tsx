import { memo, useContext, useState, type ReactNode } from "react";
import type { CoreApi } from "../../../../../packages/client-core/api";
import { AssignmentNavigation, PlanRequirements, type AssignmentSelection } from "./assignment-navigation";
import { compactRequirement } from "../../../../../packages/client-core/hyperagent/requirement-text";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import {
  records,
  text,
  number,
  record,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { activityAppearance, activityLabels } from "./work-item-activity";
import { WorkspaceRecentWork } from "./WorkspaceRecentWork";
import { WorkspacePurposeBasis } from "./WorkspacePurposeBasis";
import { ExistingTaskPicker } from "./ExistingTaskPicker";
import { choiceReferences, refersToPosition } from "./workspace-choice-text";

function labelKey(value: string) {
  return value
    .normalize("NFKC")
    .trim()
    .replace(/\s+/gu, " ")
    .toLowerCase()
    .replace(/\u00df/g, "ss")
    .replace(/\u03c2/g, "\u03c3");
}

export function confirmedAliases(row: RecordValue) {
  return Array.isArray(row.aliases) ? row.aliases.map((a) => text(a)) : [];
}

export type WorkspaceReply = {
  id: string;
  version: number;
  outcome: string;
  action: "answer" | "lookup";
};

export async function resolveWorkspaceChoice(api: CoreApi, goal: string, epoch: string,
  recipient: WorkspaceReply, reference: string, key: string) {
  const answer = recipient.action === "answer";
  const response = await api.mutate(answer ? "answerHyperTargetResolution" : "resolveHyperTarget", {
    path: { objective_id: goal, ...(answer && { resolution_id: recipient.id }) },
    headers: { "Idempotency-Key": key, "If-Match": `"${recipient.version}"` },
    body: answer ? { database_epoch: epoch, text: reference }
      : { database_epoch: epoch, resolution_id: recipient.id, reference },
  });
  const row = record(response.data);
  const waitingForTask = row.state === "needs_choice" && row.existing_task_required === true &&
    !!record(row.workspace).id && row.work_item_id === null;
  if (row.id !== recipient.id || row.objective_id !== goal ||
    (answer && !waitingForTask && (row.state !== "registered" || !row.work_item_id))) {
    throw Error("Invalid workspace receipt.");
  }
  return row;
}

export function workspaceReply(
  row: RecordValue,
  action: WorkspaceReply["action"],
): WorkspaceReply {
  return {
    id: text(row.id),
    version: number(row.version),
    outcome: text(row.outcome),
    action,
  };
}

export function isOfferedAnswer(value: string, row: RecordValue): boolean {
  if (!value.trim() || row.state !== "needs_choice" || row.existing_task_required) return false;
  const choices = records(row.candidates);
  const terms = new Set<string>();
  for (const form of choiceReferences(value)) {
    const term = labelKey(form);
    if (refersToPosition(term, choices.length)) return true;
    terms.add(term);
  }
  return choices.some((candidate) => [
    text(candidate.id), text(candidate.name), text(candidate.root_path), ...confirmedAliases(candidate),
  ].some((reference) => reference && terms.has(labelKey(reference))));
}

type TargetProps = {
  row: RecordValue;
  activity?: string;
  children: ReactNode;
};

function RegisteredTarget(props: TargetProps) {
  const nav = useContext(AssignmentNavigation);
  return <TargetCard {...props} open={nav?.open} selected={nav?.selected === props.row.work_item_id} />;
}

// The selection context changes for every card. Only the old and new
// selection need to re-render the assignment, criteria and disclosure.
const TargetCard = memo(function TargetCard({ row, activity, children, open, selected }: TargetProps & {
  open?: (item: AssignmentSelection) => void;
  selected: boolean;
}) {
  const t = useTranslation();
  const workspace = record(row.workspace);
  const [expanded, setExpanded] = useState(false);
  const received = row.instruction_received === true;
  const requirements = useContext(PlanRequirements);
  const label = text(workspace.name) || text(row.workspace_reference) || text(workspace.root_path);
  const task = text(row.work_item_id);
  const requirement = text(requirements.find(item => item.owner_task_id === task &&
    item.state !== "joint_evidence_required" && item.state !== "joint_verified" &&
    records(item.participants).length <= 1)?.text);
  const state = activity && activityLabels[activity] ? activityAppearance(activity) : undefined;
  const receiptLabel = received ? "Workspace received" : "Work item registered";
  const stateLabel = t(state && activity ? activityLabels[activity] : receiptLabel);
  const hasDetails = state || children || row.original_execution_ref || row.answer_text ||
    row.basis === "alias" || row.basis === "binding";
  const summary = <>
        <Glyph name="folder" size={16} />
        <span className="hyper-assignment-main">
          <strong data-no-i18n>{text(row.outcome)}</strong>
          <small data-no-i18n>
            {label}
          </small>
        </span>
        <span className="hyper-assignment-state" data-tone={state?.tone || (received ? "success" : "muted")}>
          <Glyph name={state?.icon ?? (received ? "right" : "clock")} size={12} />
          <span className={state?.busy ? "activity-loading" : undefined}>{stateLabel}</span>
        </span>
        <Glyph name="chevron" size={13} className="hyper-assignment-chevron" />
  </>;
  const details = expanded && <div className="hyper-assignment-detail">
          <code data-no-i18n>{text(workspace.root_path)}</code>
          {state && <small>{t(receiptLabel)}</small>}
          {!!row.original_execution_ref && <OriginalReference reference={text(row.original_execution_ref)}
            newTask={row.basis === "existing_session"} />}
          {row.basis === "alias" && (
            <small>
              {t("Matched confirmed alias")} · {text(row.workspace_reference)}
            </small>
          )}
          {row.basis === "binding" && <small>{t("Confirmed in the previous plan")}</small>}
          {!!row.adoption_run_id && (
            <small>
              {t(
                row.basis === "native_run" && !received
                  ? "Selected for handover"
                  : "Original task selected",
              )}
            </small>
          )}
          {!!row.answer_text && !row.adoption_run_id && (
            <small>
              {t("Your answer")} · {text(row.answer_text)}
            </small>
          )}
          {children}
        </div>;
  if (open && task) return <div className="hyper-assignment hyper-linked-assignment" data-selected={selected}>
    <button type="button" className="hyper-assignment-link" aria-label={text(row.outcome) + " · " + label}
      aria-description={stateLabel}
      onClick={() => open({ id: task, workspace: label, outcome: text(row.outcome), requirement,
        rootPath: text(workspace.root_path) })}>
      {summary}
      {requirement && requirement !== row.outcome && <span className="hyper-assignment-criterion"
        title={requirement} data-no-i18n>{compactRequirement(requirement)}</span>}
    </button>
    {hasDetails ?
    <details className="hyper-workspace-disclosure" onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary aria-label={t("Workspace details")} title={t("Workspace details")}>
        <Glyph name="more" size={14} />
      </summary>
      {details}
    </details> : null}
  </div>;
  return <details className="hyper-assignment" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>{summary}</summary>{details}
  </details>;
});

function OriginalReference({ reference, newTask = false }: { reference: string; newTask?: boolean }) {
  const t = useTranslation();
  return (
    <small className="hyper-native-reference">
      <span>{t(newTask ? "New task in this session" : "Original execution")}</span>
      {" · "}<code data-no-i18n>{reference}</code>
    </small>
  );
}

export function WorkspaceTargets({
  rows,
  activities,
  enabled,
  choose,
  confirm,
  confirmationError,
  adoptionScope,
}: {
  rows: RecordValue[];
  activities?: ReadonlyMap<string, string>;
  enabled: boolean;
  choose?: (value: WorkspaceReply) => void;
  confirm?: (target: WorkspaceReply, workspaceId: string) => void;
  confirmationError?: { id: string; version: number; message: string };
  adoptionScope?: { objective: string; epoch: string };
}) {
  const [open, setOpen] = useState("");
  const chooseWorkspace = enabled ? choose : undefined;
  const pendingTaskCount = rows.filter((row) => row.existing_task_required === true).length;
  return (
    <Localized>
      <div className="hyper-targets">
        {rows.map((row) => {
          const registered = row.state === "registered";
          const choices = records(row.candidates);
          const onlyWorkspace = row.state === "needs_choice" && choices.length === 1 ? text(choices[0].id) : "";
          const choiceKey = JSON.stringify([
            row.id,
            row.version,
            adoptionScope,
          ]);
          if (row.existing_task_required) {
            const workspace = record(row.workspace);
            const canSelect = enabled && adoptionScope;
            return (
              <section className="hyper-target hyper-task-choice" key={text(row.id)}>
                <header>
                  <Glyph name="folder" size={16} />
                  <strong data-no-i18n>{text(workspace.name)}</strong>
                  <code className="hyper-target-path" data-no-i18n>{text(workspace.root_path)}</code>
                </header>
                <p data-no-i18n>{text(row.outcome)}</p>
                {!!row.original_execution_ref && <OriginalReference reference={text(row.original_execution_ref)} />}
                {canSelect && (pendingTaskCount === 1 || open === choiceKey) ? (
                  <ExistingTaskPicker key={choiceKey} target={row} {...adoptionScope} />
                ) : canSelect ? (
                  <Button icon="branch" iconOnly={false} onClick={() => setOpen(choiceKey)}>
                    Choose the original task
                  </Button>
                ) : (
                  <small>Awaiting original task selection</small>
                )}
              </section>
            );
          }
          const canAdopt = adoptionScope && enabled && row.basis !== "existing_session" && !row.instruction_received;
          const adoptionPanel = canAdopt && open === choiceKey && (
            <ExistingTaskPicker key={choiceKey} target={row} {...adoptionScope} close={() => setOpen("")} />
          );
          const adoptionAction = canAdopt && !adoptionPanel && (
            <Button type="button" icon="branch" iconOnly={false} className="hyper-adoption-action"
              onClick={() => setOpen(choiceKey)}>
              {row.adoption_run_id ? "Change selected task" : "Continue an existing task"}
            </Button>
          );
          if (registered) {
            return (
              <RegisteredTarget key={text(row.id)} row={row} activity={activities?.get(text(row.work_item_id))}>
                {adoptionPanel || adoptionAction}
              </RegisteredTarget>
            );
          }
          return (
            <section className="hyper-target" key={text(row.id)}>
              <header>
                <Glyph name="folder" size={15} />
                <strong>Which workspace should handle this?</strong>
              </header>
              <p data-no-i18n>{text(row.outcome)}</p>
              {choices.length > 0 && (
                <ol>
                  {choices.map((candidate) => (
                    <li key={text(candidate.id)}>
                      <strong data-no-i18n>{text(candidate.name)}</strong>
                      <span className="hyper-target-path" data-no-i18n>
                        {text(candidate.root_path)}
                      </span>
                      {!!candidate.description && (
                        <p data-no-i18n>{text(candidate.description)}</p>
                      )}
                      {confirmedAliases(candidate).length > 0 && (
                        <small>
                          <span>Confirmed aliases</span>
                          {" · "}
                          <span data-no-i18n>
                            {confirmedAliases(candidate).join(" · ")}
                          </span>
                        </small>
                      )}
                      {!!candidate.description && (
                        <WorkspacePurposeBasis
                          workspaceId={text(candidate.id)}
                          version={number(candidate.version)}
                        />
                      )}
                      <WorkspaceRecentWork
                        workspaceId={text(candidate.id)}
                        match={
                          candidate.recent_match
                            ? record(candidate.recent_match)
                            : undefined
                        }
                      />
                    </li>
                  ))}
                </ol>
              )}
              {choices.length === 0 && (
                <small>
                  Enter a more specific name or a full workspace path.
                </small>
              )}
              {(chooseWorkspace || adoptionAction) && (
                <div className="hyper-target-actions" role="group" aria-label="Workspace actions">
                  {chooseWorkspace && <>
                    {onlyWorkspace && confirm ? (
                      <Button type="button" icon="check" primary
                        onClick={() => confirm(workspaceReply(row, "answer"), onlyWorkspace)}>
                        Confirm workspace
                      </Button>
                    ) : choices.length > 0 && (
                      <Button
                        type="button"
                        icon="chat"
                        iconOnly={false}
                        onClick={() => chooseWorkspace(workspaceReply(row, "answer"))}
                      >
                        Reply to this question
                      </Button>
                    )}
                    <Button
                      type="button"
                      icon="search"
                      iconOnly={false}
                      onClick={() => chooseWorkspace(workspaceReply(row, "lookup"))}
                    >
                      Look up workspace
                    </Button>
                  </>}
                  {adoptionAction}
                </div>
              )}
              {confirmationError && confirmationError.id === row.id && confirmationError.version === row.version && (
                <p className="hyper-read-error" role="alert">{confirmationError.message}</p>
              )}
              {adoptionPanel}
            </section>
          );
        })}
      </div>
    </Localized>
  );
}
