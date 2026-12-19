import { useId, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { usePreferences } from "../../preferences";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { WorkspaceInstruction } from "../shared/WorkspaceInstruction";

function Receipts({ task }: { task: RecordValue }) {
  const t = useTranslation();
  const client = useClient();
  const { preferences } = usePreferences();
  const page = useCoordinationPage(
    "listHyperTaskInstructions",
    {
      objective_id: text(task.objective_id),
    },
    { task_id: text(task.id) },
  );
  return (
    <>
      <PageMessage
        page={page}
        empty="No received instructions are available."
      />
      <ol className="hyper-instruction-list">
        {page.rows.map((row) => {
          const instant = text(row.delivered_at);
          return (
            <li key={text(row.id)}>
              <header>
                <strong>{t("Workspace received")}</strong>
                <time dateTime={instant}>
                  {new Date(instant).toLocaleString(preferences.language, { hourCycle: "h23" })}
                </time>
              </header>
              <WorkspaceInstruction value={text(row.text)} />
              <button
                className="text-button"
                type="button"
                onClick={() => {
                  client.selectWorkspace(text(task.workspace_id));
                  client.selectSession(text(task.session_id), {
                    kind: "message",
                    role: "coordinator",
                    id: text(row.message_id),
                    version: number(row.message_version),
                    digest: text(row.message_digest),
                  });
                }}
              >
                <Glyph name="chat" size={13} /> {t("Open original instruction")}
              </button>
            </li>
          );
        })}
      </ol>
      <Pager page={page} />
    </>
  );
}

export function ReceivedInstructions({ task, initiallyOpen = false }: { task: RecordValue; initiallyOpen?: boolean }) {
  const t = useTranslation();
  const [open, setOpen] = useState(initiallyOpen);
  const id = useId();
  return (
    <section className="hyper-joint-history">
      <button
        type="button"
        className="text-button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        <Glyph name={open ? "caret" : "chevron"} size={12} />{" "}
        {t("Received instructions")}
      </button>
      <div id={id}>{open && <Receipts task={task} />}</div>
    </section>
  );
}
