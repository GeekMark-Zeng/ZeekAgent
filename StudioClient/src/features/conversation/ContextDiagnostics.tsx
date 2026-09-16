import { Localized, useTranslation } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";
import { Badge } from "../../ui";
import { DataView } from "../shared/DataView";

function count(value: unknown) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? value.toLocaleString()
    : "—";
}

function InputEstimate({ details }: { details: RecordValue }) {
  const t = useTranslation();
  const split =
    details.system_tokens !== undefined ||
    details.conversation_tokens !== undefined;
  const categories = split
    ? [
        ["system_tokens", "System instructions"],
        ["conversation_tokens", "Conversation messages"],
      ]
    : [["message_tokens", "Message tokens"]];
  const names = Array.isArray(details.tool_names)
    ? details.tool_names.filter(
        (name): name is string => typeof name === "string",
      )
    : null;
  return (
    <Localized>
      <section
        className="context-diagnostic-card"
        aria-label={t("Model input estimate")}
      >
        <div className="context-heading">
          <h4>Model input estimate</h4>
          <Badge>Local estimate</Badge>
        </div>
        <dl className="context-facts">
          {[
            ...categories,
            ["tool_tokens", "Tool definitions"],
            ["response_format_tokens", "Response format"],
          ].map(([key, label]) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd>{count(details[key])}</dd>
            </div>
          ))}
        </dl>
        <p className="muted small">
          Observed input estimates are separate from provider billing. Image
          costs use a fixed estimate.
        </p>
        <h5>Observed tools</h5>
        {details.tools_parameter_present === true && names?.length ? (
          <div className="context-tool-names" data-no-i18n>
            {names.map((name, index) => (
              <code key={`${name}:${index}`}>{name}</code>
            ))}
          </div>
        ) : (
          <p className="muted small">
            {details.tools_parameter_present === false
              ? "The observer did not receive tool parameters. The request may still contain tools."
              : details.tools_parameter_present === true && names
                ? "No named tools were observed in the supplied parameters."
                : "Tool parameter observation is unavailable."}
          </p>
        )}
      </section>
    </Localized>
  );
}

function ProjectBrief({ details }: { details: RecordValue }) {
  const t = useTranslation();
  const snapshot = record(details.snapshot);
  const fields = [
    ["execution_mode", "Execution mode"],
    ["execution_os", "Execution OS"],
    ["host_os", "Host OS"],
    ["shell_default", "Default shell"],
    ["shell_working_directory", "Shell working directory"],
    ["file_tool_root", "File tool root"],
  ];
  return (
    <Localized>
      <section
        className="context-diagnostic-card"
        aria-label={t("Project brief")}
      >
        <div className="context-heading">
          <h4>Project brief</h4>
          <Badge>Included in model input</Badge>
        </div>
        <dl className="context-facts">
          {fields
            .filter(([key]) => snapshot[key] !== undefined)
            .map(([key, label]) => (
              <div key={key}>
                <dt>{label}</dt>
                <dd data-no-i18n>{text(snapshot[key]) || "—"}</dd>
              </div>
            ))}
        </dl>
        {snapshot.shell_availability_probed === false && (
          <p className="muted small">Shell availability was not probed.</p>
        )}
        {(snapshot.budget_truncated === true ||
          snapshot.directory_truncated === true ||
          records(snapshot.omissions).length > 0) && (
          <p className="inline-notice">
            Some project facts were omitted or truncated.
          </p>
        )}
        <p className="muted small">
          Captured facts from this model input. They do not grant permissions or
          verify project commands.
        </p>
        <details>
          <summary>Snapshot and provenance</summary>
          <DataView value={details} />
        </details>
      </section>
    </Localized>
  );
}

export function ContextDiagnostics({
  diagnostics,
}: {
  diagnostics: RecordValue[];
}) {
  return (
    <Localized>
      <div className="context-diagnostics">
        {diagnostics.map((diagnostic, index) => {
          const details = record(diagnostic.details);
          if (diagnostic.code === "context_token_estimate")
            return <InputEstimate key={index} details={details} />;
          if (diagnostic.code === "project_brief")
            return <ProjectBrief key={index} details={details} />;
          if (diagnostic.code === "project_brief_omitted")
            return (
              <section className="context-diagnostic-card" key={index}>
                <h4>Project brief omitted</h4>
                <p className="muted small">
                  Project facts were omitted because of permissions, limits, or
                  availability.
                </p>
                <dl className="context-facts">
                  <div>
                    <dt>Brief token budget</dt>
                    <dd>{count(details.budget_tokens)}</dd>
                  </div>
                </dl>
              </section>
            );
          return null;
        })}
      </div>
    </Localized>
  );
}
