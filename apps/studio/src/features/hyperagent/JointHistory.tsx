import { useId, useState } from "react";
import { downloadFile } from "../../../../../packages/desktop-bridge/channel-client";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { BrowserReportLink } from "./BrowserReportLink";

function OriginalReportFile({ artifact, process }: { artifact: string; process: string }) {
  const t = useTranslation();
  const { notice } = useClient();
  return <button type="button" className="text-button" onClick={() =>
    void downloadFile(artifact, `verification-${process}.json`).catch(error => {
      if (error.code !== "client_cancelled") notice(String(error.message || error));
    })}><Glyph name="download" size={13} />{t("Download original JSON")}</button>;
}

function Attempts({ goal, task }: { goal: string; task: RecordValue }) {
  const page = useCoordinationPage(
    "listHyperJointAttempts",
    { objective_id: goal },
    { task_id: text(task.id) },
  );
  const t = useTranslation();
  return (
    <>
      <PageMessage page={page} empty="No joint verification attempts." />
      <ol className="hyper-joint-attempts">
        {page.rows.map((row) => {
          const check = record(row.check),
            source = record(row.source);
          const snapshot = text(row.snapshot_digest).replace(/^sha256:/, "");
          const upstream = records(source.upstream);
          const passed = check.status === "passed";
          const historical = passed && check.resource_confirmed === false;
          return (
            <li key={text(row.process_id) + ":" + number(check.browser_step)}>
              <strong data-status={historical ? "historical" : text(check.status)}>
                {t(historical ? "Earlier verification" : passed ? "Passed" : "Failed")}
              </strong>
              <span data-no-i18n>{text(check.requirement)}</span>
              <code data-no-i18n title={text(source.digest)}>
                {text(source.path)} · v{number(source.publication_version)}
              </code>
              {upstream.length > 0 && (
                <details className="hyper-version-sources">
                  <summary>{t("Upstream versions used")} ({upstream.length})</summary>
                  {upstream.map((file) => (
                    <code data-no-i18n key={text(file.handoff_id)} title={text(file.digest)}>
                      {text(file.path)} · v{number(file.publication_version)}
                    </code>
                  ))}
                </details>
              )}
              <small title={text(row.snapshot_digest)}>
                {t("Page snapshot")} ·{" "}
                <code data-no-i18n>{snapshot.slice(0, 12)}</code>
              </small>
              <div className="hyper-exchanges">
                {[record(check.write), record(check.read)].map(
                  (exchange, index) => (
                    <code key={index} data-no-i18n>
                      {text(exchange.method)} {number(exchange.status)}
                    </code>
                  ),
                )}
              </div>
              {check.value_confirmed === false &&
                [check.write, check.read].every((exchange) => {
                  const status = number(record(exchange).status);
                  return status >= 200 && status < 300;
                }) && (
                  <small>
                    {t(
                      "The saved value was not confirmed by the service response.",
                    )}
                  </small>
                )}
              {check.resource_confirmed === false && check.value_confirmed === true && (
                <small>{t("The read could not be matched to the saved record.")}</small>
              )}
              {!!row.report_artifact_id && <details className="hyper-report-originals"><summary>{t("Technical details")}</summary>
                <OriginalReportFile artifact={text(row.report_artifact_id)} process={text(row.process_id)} />
              </details>}
              <BrowserReportLink task={task} report={row} />
            </li>
          );
        })}
      </ol>
      <Pager page={page} />
    </>
  );
}

export function JointHistory({ goal, task, initiallyOpen = false }: {
  goal: string; task: RecordValue; initiallyOpen?: boolean;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const id = useId();
  return (
    <Localized>
      <section className="hyper-joint-history">
        <button
          className="text-button"
          type="button"
          aria-controls={id}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Glyph name={open ? "caret" : "chevron"} size={12} /> Joint
          verification history
        </button>
        <div id={id}>{open && <Attempts goal={goal} task={task} />}</div>
      </section>
    </Localized>
  );
}
