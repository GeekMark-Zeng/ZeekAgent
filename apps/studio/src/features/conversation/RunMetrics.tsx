import { useEffect } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { IconButton } from "../../../../../packages/design-system/ui";
import { harnessLabel, harnessMode } from "../../../../../packages/client-core/shared/harness-mode";
import "./run-metrics.css";

const activities: Record<string, string> = {
  intent: "Intent analysis",
  implementation: "Implementation",
  repair: "Repair",
  verification: "Verification",
  report_correction: "Report correction",
  summary: "Context compression",
  delivery: "Final answer",
  job: "Background job",
  probe: "Model test",
  agent: "Other model calls",
  unknown: "Unclassified",
};

const sources: Record<string, string> = {
  draft: "Task selection",
  workspace: "Workspace setting",
  user: "User setting",
  default: "Product default",
};

const actions: Record<string, string> = {
  archive: "Archived by the agent",
  summarize: "Summarized by the agent",
  automatic: "Duplicate or older results",
  pin: "Kept in context",
  unpin: "No longer pinned",
  restore: "Originals restored",
};

function amount(value: unknown) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? value
    : null;
}

function count(value: unknown) {
  return amount(value)?.toLocaleString() ?? "—";
}

function subtotal(row: RecordValue, key: string) {
  const part = record(record(row.partial_usage)[key]);
  const reported = amount(part.reported_requests);
  const total = amount(row.requests);
  const sum = amount(part.known_sum);
  return reported !== null &&
    total !== null &&
    sum !== null &&
    reported > 0 &&
    reported < total
    ? { sum, reported }
    : null;
}

function usageCount(row: RecordValue, key: string, value = row[key]) {
  if (amount(value) !== null) return count(value);
  const part = subtotal(row, key);
  return part ? "\u2265 " + count(part.sum) : count(null);
}

export function inputParts(input: RecordValue) {
  const system = amount(input.system_tokens);
  const project = amount(input.project_tokens);
  const history = amount(input.conversation_tokens);
  const results = amount(input.tool_result_tokens);
  const splitProjects =
    system !== null && project !== null && system >= project;
  const splitHistory =
    history !== null && results !== null && history >= results;
  return [
    {
      label: splitHistory ? "Conversation history" : "Session messages",
      value: splitHistory ? history - results : history,
      tone: "blue",
    },
    ...(splitHistory
      ? [{ label: "Tool results", value: results, tone: "green" }]
      : []),
    {
      label: "Tool definitions",
      value: amount(input.tool_tokens),
      tone: "violet",
    },
    {
      label: "System instructions",
      value: splitProjects ? system - project : system,
      tone: "amber",
    },
    ...(splitProjects
      ? [{ label: "Project context", value: project, tone: "teal" }]
      : []),
    {
      label: "Response format",
      value: amount(input.response_format_tokens),
      tone: "neutral",
    },
  ];
}

export function InputComposition({ input }: { input: RecordValue }) {
  const t = useTranslation();
  const parts = inputParts(input);
  const total = parts.some((part) => part.value === null)
    ? null
    : parts.reduce((sum, part) => sum + (part.value ?? 0), 0);
  return (
    <section
      className="context-diagnostic-card usage-composition"
      aria-label={t("Latest execution input")}
    >
      <div className="usage-heading">
        <h4>{t("Latest execution input")}</h4>
        <strong>
          {total !== null
            ? "~" + count(total) + " " + t("tokens")
            : t("Local estimate")}
        </strong>
      </div>
      {total !== null && total > 0 && (
        <div className="usage-stack" aria-hidden="true">
          {parts.map(({ label, tone, value }) =>
            value ? (
              <span key={label} data-tone={tone} style={{ flexGrow: value }} />
            ) : null,
          )}
        </div>
      )}
      <dl className="usage-legend">
        {parts.map(({ label, tone, value }) => (
          <div key={label}>
            <dt>
              <i aria-hidden="true" data-tone={tone} />
              {t(label)}
            </dt>
            <dd>{count(value)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const workingCategories = {
  sources: "File and artifact reads",
  exploration: "Directory and search results",
  validation: "Validation output",
  browser: "Browser observations",
  discussion: "Earlier replies",
  phase_notes: "Completed phase notes",
};

function WorkingBreakdown({ details }: { details: RecordValue }) {
  const t = useTranslation();
  const rows = Object.entries(workingCategories)
    .map(([key, label]) => ({
      label,
      value: amount(details["reclaimable_" + key]) ?? 0,
    }))
    .filter(({ value }) => value > 0)
    .sort((left, right) => right.value - left.value);
  if (!rows.length) return null;
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  return (
    <details className="working-categories">
      <summary>{t("What can be archived?")}</summary>
      <dl aria-label={t("Estimated reclaimable tokens")}>
        {rows.map(({ label, value }) => (
          <div key={label}>
            <dt>{t(label)}</dt>
            <dd>
              <span aria-hidden="true">
                <i style={{ width: (value / total) * 100 + "%" }} />
              </span>
              <b>~{count(value)}</b>
            </dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export function WorkingFacts({ details }: { details: RecordValue }) {
  const t = useTranslation();
  const action = actions[text(details.last_action)];
  const savings = amount(details.saved_tokens_estimate);
  const other = amount(details.compaction_saved_tokens);
  const discarded = amount(details.ignored_revisions) ?? 0;
  return (
    <section
      className="context-diagnostic-card usage-working"
      aria-label={t("Working context")}
    >
      <div className="usage-heading">
        <h4>{t("Working context")}</h4>
        {action && <span>{t(action)}</span>}
      </div>
      <dl className="usage-legend">
        <div>
          <dt>{t("Archived groups")}</dt>
          <dd>{count(details.archived)}</dd>
        </div>
        <div>
          <dt>{t("Protected groups")}</dt>
          <dd>{count(details.protected_groups)}</dd>
        </div>
        <div>
          <dt>{t("Pinned groups")}</dt>
          <dd>{count(details.pinned)}</dd>
        </div>
        <div>
          <dt>{t("Reclaimable tokens")}</dt>
          <dd>{count(details.reclaimable_tokens_estimate)}</dd>
        </div>
      </dl>
      <WorkingBreakdown details={details} />
      {savings !== null && savings > 0 && (
        <p className="usage-saving">
          {t("Estimated tokens saved by projection")} <b>{count(savings)}</b>
        </p>
      )}
      {other !== null && other > 0 && (
        <p className="usage-saving">
          {t("Estimated tokens saved by compression")} <b>{count(other)}</b>
        </p>
      )}
      {discarded > 0 && (
        <p role="status">
          {t(
            "An unavailable edit was ignored. Original records are preserved.",
          )}
        </p>
      )}
    </section>
  );
}

function Partition({
  values,
  labels,
}: {
  values: RecordValue;
  labels: Record<string, string>;
}) {
  const t = useTranslation();
  return (
    <table className="usage-breakdown">
      <thead>
        <tr>
          <th scope="col">{t("Category")}</th>
          <th scope="col">{t("Calls")}</th>
          <th scope="col">{t("Input")}</th>
          <th scope="col">{t("Output")}</th>
        </tr>
      </thead>
      <tbody>
        {Object.entries(labels).map(([key, label]) => {
          const row = record(values[key]);
          return row.requests ? (
            <tr key={key}>
              <th scope="row">{t(label)}</th>
              <td>{count(row.requests)}</td>
              <td>{usageCount(row, "input_tokens")}</td>
              <td>{usageCount(row, "output_tokens")}</td>
            </tr>
          ) : null;
        })}
      </tbody>
    </table>
  );
}

export function UsageDetails({
  data,
  reload,
}: {
  data: RecordValue;
  reload?: () => void;
}) {
  const t = useTranslation();
  const usage = record(data.usage);
  const working = record(data.working_context);
  const input = record(data.latest_input);
  const mode = harnessMode(data.harness_mode);
  const source = sources[text(data.harness_mode_source)];
  const currency = text(usage.currency);
  const cost = amount(usage.cost_amount);
  const partial =
    amount(usage.total_tokens) === null ? subtotal(data, "total_tokens") : null;
  const hasSubtotals = Object.keys(record(data.partial_usage)).length > 0;
  return (
    <div className="usage-details">
      <section
        className="context-diagnostic-card usage-main"
        aria-label={t("Task totals")}
      >
        <div className="usage-heading">
          <h4>{t("Task totals")}</h4>
          {mode && (
            <span>
              {t(harnessLabel(mode))}
              {source ? " · " + t(source) : ""}
            </span>
          )}
          {reload && (
            <IconButton icon="refresh" label="Refresh usage" onClick={reload} />
          )}
        </div>
        <div className="usage-primary">
          <strong>
            {usageCount(data, "total_tokens", usage.total_tokens)}
          </strong>
          <span>{t("tokens")}</span>
          <span>
            {partial ? (
              <>
                {t("Calls with totals")} {count(partial.reported)} /{" "}
                {count(data.requests)}
              </>
            ) : (
              <>
                {count(data.requests)} {t("calls")}
              </>
            )}
          </span>
        </div>
        <dl className="usage-legend">
          {[
            ["Input tokens", "input_tokens"],
            ["Output tokens", "output_tokens"],
            ["Cache read", "cache_read_tokens"],
            ["Cache write", "cache_creation_tokens"],
            ["Reasoning tokens", "reasoning_tokens"],
          ].map(([label, key]) => (
            <div key={key}>
              <dt>{t(label)}</dt>
              <dd>{usageCount(data, key, usage[key])}</dd>
            </div>
          ))}
          {!partial &&
            currency &&
            usage.estimated === false &&
            usage.source === "provider" &&
            cost !== null && (
              <div>
                <dt>{t("Reported cost")}</dt>
                <dd data-no-i18n>
                  {cost.toLocaleString(undefined, { maximumFractionDigits: 9 })}{" "}
                  {currency}
                </dd>
              </div>
            )}
        </dl>
        <p className="muted small">
          {hasSubtotals
            ? t(
                "A lower bound counts only reported tokens. A dash means no data. Cache and reasoning are included.",
              )
            : t(
                "Cache and reasoning tokens are included in the totals. A dash means unreported.",
              )}
        </p>
        {!!data.requests && (
          <details>
            <summary>{t("Usage by agent and activity")}</summary>
            <h5>{t("By agent")}</h5>
            <Partition
              labels={{ main: "Main agent", child: "Subagents" }}
              values={record(data.actor)}
            />
            <h5>{t("By activity")}</h5>
            <Partition labels={activities} values={record(data.activity)} />
            <p className="muted small">
              {t("Both tables describe the same calls.")}
            </p>
          </details>
        )}
      </section>
      {Object.keys(input).length > 0 && <InputComposition input={input} />}
      {Object.keys(working).length > 0 && <WorkingFacts details={working} />}
    </div>
  );
}

export function RunMetrics({
  runId,
  version,
}: {
  runId: string;
  version?: number;
}) {
  const { api, connected } = useClient();
  const t = useTranslation();
  const path = { run_id: runId };
  const metrics = useQuery("getRunMetrics", { path }, !!runId);
  useEffect(() => {
    if (!runId || !connected) return;
    const options = { path: { run_id: runId } };
    if (!api.snapshot(api.key("getRunMetrics", options)).loaded) return;
    const timeout = window.setTimeout(() => {
      void api.read("getRunMetrics", options, true).catch(() => {});
    }, 400);
    return () => window.clearTimeout(timeout);
  }, [runId, version, api, connected]);
  const reload = () => void metrics.reload().catch(() => {});
  if (!runId) return null;
  if (metrics.error)
    return (
      <div className="usage-heading" role="status">
        <span>{t("Usage details are unavailable.")}</span>
        <IconButton icon="refresh" label="Refresh usage" onClick={reload} />
      </div>
    );
  if (!metrics.loaded || metrics.row.run_id !== runId)
    return (
      <p role="status" className="muted small">
        {t("Loading usage…")}
      </p>
    );
  return <UsageDetails data={metrics.row} reload={reload} />;
}
