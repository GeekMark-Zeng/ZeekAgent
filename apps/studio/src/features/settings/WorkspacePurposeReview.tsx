import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import {
  PurposeEvidence,
  PurposeState,
} from "../hyperagent/WorkspacePurposeBasis";

const checkLabels: Record<string, string> = {
  verified: "Supported by a report",
  unverified: "No supporting report",
  stale: "Evidence over 30 days old",
  review_needed: "Suggestion pending",
  conflicting: "Conflicting reports",
};

export function WorkspacePurposeReview({
  id,
  editing,
}: {
  id: string;
  editing: boolean;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const { preferences } = usePreferences();
  const [pages, setPages] = useState<string[]>([]);
  const cursor = pages.at(-1);
  const path = { workspace_id: id };
  const options = cursor ? { path, query: { cursor } } : { path };
  const page = useQuery("getHyperWorkspaceProfile", options);
  const cacheKey = api.key("getHyperWorkspaceProfile", options);
  useEffect(
    () => () => api.evict("getHyperWorkspaceProfile", options),
    [api, cacheKey],
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);
  const retry = useRef({ identity: "", key: "" });
  const verified = record(page.row.verified_source);
  const suggestions = records(page.row.suggestions);
  const next = text(page.row.next_cursor);
  async function decide(
    suggestion: RecordValue,
    decision: "accept" | "ignore",
  ) {
    if (editing || pending.current) return;
    const source = record(suggestion.source);
    const identity = JSON.stringify([
      id,
      page.row.database_epoch,
      page.row.version,
      suggestion.id,
      source.id,
      source.version,
      source.digest,
      decision,
    ]);
    if (identity !== retry.current.identity)
      retry.current = { identity, key: crypto.randomUUID() };
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      await api.mutate("decideHyperWorkspacePurpose", {
        path: { ...path, suggestion_id: text(suggestion.id) },
        headers: {
          ...versionHeaders(page.row),
          "Idempotency-Key": retry.current.key,
        },
        body: {
          decision,
          database_epoch: text(page.row.database_epoch),
          source_id: text(source.id),
          source_version: number(source.version),
          source_digest: text(source.digest),
        },
      });
      setPages([]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      void page.reload().catch(() => {});
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  if (page.error)
    return (
      <p role="alert" className="error-panel">
        {page.error.message}
        <button
          className="text-button"
          onClick={() => {
            setPages([]);
            void page.reload().catch(() => {});
          }}
        >
          {t("Retry")}
        </button>
      </p>
    );
  if (!page.loaded) return null;
  return (
    <section
      className="purpose-review"
      aria-label={t("Workspace purpose evidence")}
    >
      <PurposeState profile={page.row} />
      {!!verified.id && (
        <div>
          <strong>{t("Last confirmed by a report")}</strong>
          <PurposeEvidence key={text(verified.id)} source={verified} />
        </div>
      )}
      {suggestions.length > 0 && <div className="purpose-review-heading">
        <h4>{t("Suggested purpose")}</h4>
        <dl><dt>{t("Current purpose")}</dt><dd data-no-i18n>{text(page.row.description) || "—"}</dd></dl>
      </div>}
      {suggestions.map((suggestion) => (
        <article key={text(suggestion.id)}>
          <dl>
            <dt>{t("Proposed purpose")}</dt>
            <dd data-no-i18n>{text(suggestion.description)}</dd>
          </dl>
          <PurposeEvidence
            key={text(record(suggestion.source).id)}
            source={record(suggestion.source)}
          />
          <div className="settings-action-row">
            <Button
              disabled={busy || editing}
              onClick={() => void decide(suggestion, "ignore")}
            >
              {t("Ignore suggestion")}
            </Button>
            <Button
              primary
              disabled={busy || editing}
              onClick={() => void decide(suggestion, "accept")}
            >
              {t("Use suggested purpose")}
            </Button>
          </div>
        </article>
      ))}
      {error && (
        <p role="alert" className="error-panel">
          {error}
        </p>
      )}
      {(pages.length > 0 || next) && (
        <nav className="hyper-pager">
          <Button
            disabled={busy || !pages.length}
            onClick={() => setPages(pages.slice(0, -1))}
          >
            {t("Previous page")}
          </Button>
          <Button
            disabled={busy || !next}
            onClick={() => setPages([...pages, next])}
          >
            {t("Next page")}
          </Button>
        </nav>
      )}
      {!!page.row.checked_at && (
        <small className="workspace-profile-time">
          {t("Directory last checked")} ·{" "}
          <time dateTime={text(page.row.checked_at)}>
            {new Intl.DateTimeFormat(preferences.language, {
              dateStyle: "medium",
              timeStyle: "short",
            }).format(new Date(text(page.row.checked_at)))}
          </time>
          {checkLabels[text(page.row.checked_state)] && (
            <> · {t(checkLabels[text(page.row.checked_state)])}</>
          )}
        </small>
      )}
    </section>
  );
}
