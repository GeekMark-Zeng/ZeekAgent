import { useId, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { activityLabels } from "./work-item-activity";

export function ExistingTaskPicker({
  target,
  objective,
  epoch,
  close,
}: {
  target: RecordValue;
  objective: string;
  epoch: string;
  close?: () => void;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const group = useId();
  const workspace = text(record(target.workspace).id);
  const page = useCoordinationPage(
    "listHyperAdoptionCandidates",
    { resolution_id: text(target.id), ...(workspace && { workspace_id: workspace }) },
  );
  const [selection, setSelection] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const attempt = useRef<{ source: string; key: string } | null>(null);
  const selected = page.rows.find((row) => row.source_version === selection);

  async function adopt() {
    if (!selected || pending) return;
    if (attempt.current?.source !== selection)
      attempt.current = { source: selection, key: crypto.randomUUID() };
    setPending(true);
    setError("");
    try {
      const response = await api.mutate("adoptHyperTask", {
        path: { objective_id: objective },
        headers: {
          ...versionHeaders(target),
          "Idempotency-Key": attempt.current.key,
        },
        body: {
          database_epoch: epoch,
          resolution_id: text(target.id),
          run_id: text(selected.run_id),
          source_version: selection,
        },
      });
      const receipt = record(response.data);
      if (
        receipt.id !== target.id ||
        receipt.objective_id !== objective ||
        receipt.adoption_run_id !== selected.run_id
      )
        throw Error(t("The selected task could not be confirmed."));
      close?.();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      void page.reload().catch(() => {});
    } finally {
      setPending(false);
    }
  }

  return (
    <fieldset className="hyper-adoption-picker" disabled={pending}>
      <legend>{t(target.existing_task_required ? "Choose the original task" : "Continue an existing task")}</legend>
      <p>
        {t("Active tasks accept the instruction at a safe point. Completed tasks continue in a new turn.")}
      </p>
      <PageMessage
        page={page}
        empty={target.original_execution_ref
          ? "No eligible task matches this reference."
          : "No eligible tasks in this workspace selection."}
      />
      <div className="hyper-adoption-options">
        {page.rows.map((row) => (
          <label key={text(row.run_id)}>
            <input
              type="radio"
              name={group}
              checked={selected === row}
              onChange={() => {
                setSelection(text(row.source_version));
                setError("");
              }}
            />
            <span data-no-i18n>
              <strong>{text(row.goal) || text(row.session_title)}</strong>
              <small>
                {t(activityLabels[text(row.run_status)] || "Completed")}
                {!target.original_execution_ref && (
                  <>
                    {" · "}{text(row.workspace_name)}
                    {!!row.session_title && row.session_title !== row.goal && <> · {text(row.session_title)}</>}
                  </>
                )}
                {" · "}
                <bdi title={text(row.development_id)}>
                  {text(row.development_id).slice(-8)}
                </bdi>
              </small>
            </span>
          </label>
        ))}
      </div>
      <Pager page={page} />
      {error && <p role="alert">{error}</p>}
      <div className="hyper-target-actions">
        <Button
          primary
          disabled={!selected || pending}
          onClick={() => void adopt()}
        >
          Use selected task
        </Button>
        {close && <Button onClick={close}>Cancel</Button>}
      </div>
    </fieldset>
  );
}
