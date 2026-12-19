import { useEffect, useRef, useState } from "react";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button, Field } from "../../../../../packages/design-system/ui";
import { WorkspaceRecentWork } from "../hyperagent/WorkspaceRecentWork";
import { WorkspacePurposeReview } from "./WorkspacePurposeReview";

type Draft = { base: RecordValue; purpose: string; aliases: string };

export function WorkspaceProfile({
  id,
  onDirty,
}: {
  id: string;
  onDirty: (value: boolean) => void;
}) {
  const { api, notice } = useClient();
  const t = useTranslation();
  const { preferences } = usePreferences();
  const options = { path: { workspace_id: id } };
  const query = useQuery("getWorkspace", options);
  const [draft, setDraft] = useState<Draft>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const base = draft?.base ?? query.row;
  const original = Array.isArray(base.aliases)
    ? base.aliases.map((a) => text(a))
    : [];
  const purpose = draft?.purpose ?? text(base.description);
  const raw = draft?.aliases ?? original.join("\n");
  const aliases = raw
    .split(/\r?\n/)
    .map((a) => a.trim())
    .filter(Boolean);
  const body: RecordValue = {};
  if (JSON.stringify(original) !== JSON.stringify(aliases))
    body.aliases = aliases;
  if (purpose.trim() !== text(base.description))
    body.description = purpose.trim();
  const dirty = Object.keys(body).length > 0;
  useEffect(() => {
    if (draft && !dirty && draft.base.version !== query.row.version)
      setDraft(undefined);
  }, [draft, dirty, query.row.version]);
  useEffect(() => {
    onDirty(dirty || busy);
    return () => onDirty(false);
  }, [onDirty, dirty, busy]);
  const change = (patch: Partial<Pick<Draft, "purpose" | "aliases">>) => {
    setDraft({ base, purpose, aliases: raw, ...patch });
    setError("");
  };
  async function save() {
    if (!dirty || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const response = await api.mutate("patchWorkspace", {
        ...options,
        headers: versionHeaders(base),
        body,
      });
      api.set("getWorkspace", options, response.data);
      api.refresh("listHyperWorkspaces");
      setDraft(undefined);
      notice("Workspace profile saved.");
    } catch (cause) {
      const detail =
        cause instanceof ServiceError ? record(cause.detail.details) : {};
      setError(
        detail.reason === "workspace_alias_conflict"
          ? [
              t("Another active workspace already uses this alias."),
              text(detail.alias),
              text(detail.workspace_name),
            ]
              .filter(Boolean)
              .join(" · ")
          : cause instanceof Error
            ? cause.message
            : String(cause),
      );
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  if (query.error && !draft)
    return (
      <p role="alert" className="error-panel">
        {query.error.message}
      </p>
    );
  if (!query.loaded) return null;
  return (
    <section
      className="settings-section-card workspace-profile"
      aria-label={t("Workspace profile")}
    >
      <h3>{t("Workspace profile")}</h3>
      {!!base.modified_at && (
        <small className="workspace-profile-time">
          {t("Last profile change")} ·{" "}
          <time dateTime={text(base.modified_at)}>
            {new Intl.DateTimeFormat(preferences.language, {
              dateStyle: "medium",
              timeStyle: "short",
            }).format(new Date(text(base.modified_at)))}
          </time>
        </small>
      )}
      <div className="settings-fields">
        <Field label="Workspace purpose">
          <textarea
            rows={2}
            maxLength={2048}
            aria-label={t("Workspace purpose")}
            disabled={busy}
            value={purpose}
            onChange={(e) => change({ purpose: e.target.value })}
          />
        </Field>
        <Field label="Confirmed aliases">
          <textarea
            rows={2}
            aria-label={t("Confirmed aliases")}
            disabled={busy}
            value={raw}
            onChange={(e) => change({ aliases: e.target.value })}
          />
        </Field>
      </div>
      <p className="settings-section-description">
        {t("Enter one alias per line. A unique alias can direct work here.")}
      </p>
      {error && (
        <p role="alert" className="error-panel">
          {error}
        </p>
      )}
      {(dirty || error) && (
        <div className="settings-action-row">
          <Button
            disabled={busy}
            onClick={() => {
              setDraft(undefined);
              setError("");
              void query.reload().catch(() => {});
            }}
          >
            {t("Discard changes")}
          </Button>
          <Button
            primary
            icon="check"
            disabled={busy || !dirty}
            onClick={() => void save()}
          >
            {t("Save workspace profile")}
          </Button>
        </div>
      )}
      <WorkspacePurposeReview key={id} id={id} editing={busy || dirty}/>
      <WorkspaceRecentWork workspaceId={id} />
    </section>
  );
}
