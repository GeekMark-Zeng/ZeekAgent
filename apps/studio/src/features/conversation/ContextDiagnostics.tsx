import { useContext } from "react";
import { toolPresentation } from "./tool-presentation";
import { LanguageContext, Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Badge } from "../../../../../packages/design-system/ui";
import { DataView } from "../shared/DataView";
import { WorkingFacts } from "./RunMetrics";

function count(value: unknown) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? value.toLocaleString()
    : "—";
}

function InputEstimate({ details }: { details: RecordValue }) {
  const t = useTranslation();
  const language = useContext(LanguageContext);
  const split =
    details.system_tokens !== undefined ||
    details.conversation_tokens !== undefined;
  const categories = split
    ? [
        ["system_tokens", "System instructions"],
        ["conversation_tokens", "Session messages"],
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
          Input estimates are separate from provider billing. Image estimates
          use measurements from this model route when available.
        </p>
        <details className="context-tool-list">
          <summary>
            Observed tools{" "}
            {names ? <span data-no-i18n>({names.length})</span> : null}
          </summary>
          {details.tools_parameter_present === true && names?.length ? (
            <div className="context-tool-names" data-no-i18n>
              {names.map((name, index) => (
                <code key={`${name}:${index}`} title={name}>
                  {language === "zh-CN" ? t(toolPresentation(name)[0]) : name}
                </code>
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
        </details>
      </section>
    </Localized>
  );
}

function ProjectBrief({ details }: { details: RecordValue }) {
  const t = useTranslation();
  const snapshot = record(details.snapshot);
  const fields = [
    ["execution_mode", "Execution environment"],
    ["execution_os", "Execution OS"],
    ["host_os", "Host OS"],
    ["shell_default", "Default shell"],
  ];
  const directory = text(snapshot.shell_working_directory);
  const fileRoot = text(snapshot.file_tool_root);
  return (
    <Localized>
      <section
        className="context-diagnostic-card"
        aria-label={t("Project brief")}
      >
        <details className="context-environment">
          <summary className="context-heading">
            <strong>Execution environment</strong>
            <Badge>Included in model input</Badge>
          </summary>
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
          {(directory || fileRoot) && (
            <div className="context-location">
              <strong>
                {directory === fileRoot
                  ? "Working directory"
                  : "Shell working directory"}
              </strong>
              <code data-no-i18n>{directory || "—"}</code>
              {fileRoot && fileRoot !== directory && (
                <>
                  <strong>File tool root</strong>
                  <code data-no-i18n>{fileRoot}</code>
                </>
              )}
              <p className="muted small">
                Files are saved directly to the workspace. Changes shows
                recorded differences.
              </p>
            </div>
          )}
          {snapshot.shell_availability_probed === false && (
            <p className="muted small">Shell availability was not probed.</p>
          )}
          {(snapshot.overview_shortened === true ||
            snapshot.directory_truncated === true ||
            records(snapshot.omissions).length > 0) && (
            <p className="inline-notice">
              Some project facts were omitted or truncated.
            </p>
          )}
          <p className="muted small">
            Captured facts from this model input. They do not grant permissions
            or verify project commands.
          </p>
          <details>
            <summary>Snapshot and provenance</summary>
            <DataView value={details} />
          </details>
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
  const t = useTranslation();
  return (
    <Localized>
      <div className="context-diagnostics">
        {diagnostics.map((diagnostic, index) => {
          const details = record(diagnostic.details);
          if (diagnostic.code === "working_context")
            return <WorkingFacts key={index} details={details} />;
          if (diagnostic.code === "shell_unavailable")
            return (
              <section
                className="context-diagnostic-card"
                key={index}
                aria-label={t("Command execution unavailable")}
              >
                <h4>Command execution unavailable</h4>
                <p className="muted small" data-no-i18n>
                  {text(diagnostic.message)}
                </p>
                <p className="muted small">
                  Change Session permissions in the message box. Changes apply
                  from the next tool call, including during a run. Existing
                  agent and tool restrictions still apply.
                </p>
              </section>
            );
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
                    <dt>Available input space (tokens)</dt>
                    <dd>{count(details.available_input_tokens)}</dd>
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
