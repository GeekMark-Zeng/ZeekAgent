import { useState, type ReactNode } from "react";
import { Localized, useTranslation } from "../../i18n";
import {
  records,
  text,
  number,
  record,
  type RecordValue,
} from "../../state/records";
import { Button, Glyph } from "../../ui";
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

function RegisteredTarget({
  row,
  children,
}: {
  row: RecordValue;
  children: ReactNode;
}) {
  const t = useTranslation();
  const workspace = record(row.workspace);
  const [expanded, setExpanded] = useState(false);
  const received = row.instruction_received === true;
  return (
    <details
      className="hyper-assignment"
      onToggle={(event) => setExpanded(event.currentTarget.open)}
    >
      <summary>
        <Glyph name="folder" size={17} />
        <span className="hyper-assignment-main">
          <strong data-no-i18n>{text(row.outcome)}</strong>
          <small data-no-i18n>
            {text(workspace.name) ||
              text(row.workspace_reference) ||
              text(workspace.root_path)}
          </small>
        </span>
        <span className="hyper-assignment-state" data-received={received}>
          <Glyph name={received ? "success" : "check"} size={13} />
          {t(received ? "Workspace received" : "Work item registered")}
        </span>
        <Glyph name="chevron" size={13} className="hyper-assignment-chevron" />
      </summary>
      {expanded && (
        <div className="hyper-assignment-detail">
          <code data-no-i18n>{text(workspace.root_path)}</code>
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
        </div>
      )}
    </details>
  );
}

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
  enabled,
  choose,
  adoptionScope,
}: {
  rows: RecordValue[];
  enabled: boolean;
  choose?: (value: WorkspaceReply) => void;
  adoptionScope?: { objective: string; epoch: string };
}) {
  const [open, setOpen] = useState("");
  const pendingTaskCount = rows.filter((row) => row.existing_task_required === true).length;
  return (
    <Localized>
      <div className="hyper-targets">
        {rows.map((row) => {
          const registered = row.state === "registered";
          const choices = records(row.candidates);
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
          const adoption =
            adoptionScope &&
            enabled &&
            row.basis !== "existing_session" &&
            !row.instruction_received &&
            (open === choiceKey ? (
              <ExistingTaskPicker
                key={choiceKey}
                target={row}
                {...adoptionScope}
                close={() => setOpen("")}
              />
            ) : (
              <Button
                icon="branch"
                iconOnly={false}
                onClick={() => setOpen(choiceKey)}
              >
                {row.adoption_run_id
                  ? "Change selected task"
                  : "Continue an existing task"}
              </Button>
            ));
          if (registered)
            return (
              <RegisteredTarget key={text(row.id)} row={row}>
                {adoption}
              </RegisteredTarget>
            );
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
                      <span data-no-i18n>{text(candidate.name)}</span>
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
              {enabled && choose && (
                <div className="hyper-target-actions">
                  {choices.length > 0 && (
                    <Button
                      icon="chat"
                      iconOnly={false}
                      onClick={() => choose(workspaceReply(row, "answer"))}
                    >
                      Reply to this question
                    </Button>
                  )}
                  <Button
                    icon="search"
                    iconOnly={false}
                    onClick={() => choose(workspaceReply(row, "lookup"))}
                  >
                    Look up workspace
                  </Button>
                </div>
              )}
              {adoption}
            </section>
          );
        })}
      </div>
    </Localized>
  );
}
