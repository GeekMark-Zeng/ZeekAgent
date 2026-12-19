import { useEffect, useId, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { OriginalReport } from "./WorkspaceReports";

export function PurposeEvidence({ source }: { source: RecordValue }) {
  const [open, setOpen] = useState(false);
  const t = useTranslation();
  const { preferences } = usePreferences();
  return (
    <div className="purpose-evidence">
      {!open && <p data-no-i18n>{text(source.summary)}</p>}
      <time dateTime={text(source.reported_at)}>
        {new Intl.DateTimeFormat(preferences.language, {
          dateStyle: "medium",
          timeStyle: "short",
        }).format(new Date(text(source.reported_at)))}
      </time>
      <button
        type="button"
        className="text-button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {t(open ? "Close workspace report" : "Open workspace report")}
      </button>
      {open && (
        <OriginalReport goal={text(source.objective_id)} source={source} />
      )}
    </div>
  );
}

export function PurposeState({ profile }: { profile: RecordValue }) {
  const t = useTranslation();
  if (profile.state === "unverified" && profile.description)
    return (
      <p className="settings-section-description">
        {t("No workspace report confirms this purpose yet.")}
      </p>
    );
  if (profile.state === "stale")
    return (
      <p role="status">
        {t("The last supporting report is over 30 days old.")}
      </p>
    );
  if (profile.state === "conflicting")
    return (
      <p role="status">
        {t("Current workspace reports describe different responsibilities.")}
      </p>
    );
  return null;
}

function PurposeSources({
  workspaceId,
  version,
}: {
  workspaceId: string;
  version?: number;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const options = { path: { workspace_id: workspaceId } };
  const page = useQuery("getHyperWorkspaceProfile", options);
  useEffect(
    () => () => api.evict("getHyperWorkspaceProfile", options),
    [api, workspaceId],
  );
  if (page.error) return <p role="alert">{page.error.message}</p>;
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  if (version && version !== page.row.version)
    return (
      <p role="status">
        {t("This workspace profile changed. Look it up again.")}
      </p>
    );
  const verified = record(page.row.verified_source);
  return (
    <div className="purpose-basis">
      <PurposeState profile={page.row} />
      {!!verified.id && (
        <PurposeEvidence key={text(verified.id)} source={verified} />
      )}
      {records(page.row.suggestions).map((suggestion) => (
        <div key={text(suggestion.id)}>
          <span>{t("Proposed purpose")}</span>
          {" · "}
          <strong data-no-i18n>{text(suggestion.description)}</strong>
          <PurposeEvidence source={record(suggestion.source)} />
        </div>
      ))}
    </div>
  );
}

export function WorkspacePurposeBasis({
  workspaceId,
  version,
}: {
  workspaceId: string;
  version?: number;
}) {
  const [open, setOpen] = useState(false);
  const id = useId(),
    t = useTranslation();
  return (
    <div className="hyper-recent">
      <button
        type="button"
        className="text-button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        {t("Workspace purpose evidence")}
      </button>
      <div id={id}>
        {open && <PurposeSources workspaceId={workspaceId} version={version} />}
      </div>
    </div>
  );
}
