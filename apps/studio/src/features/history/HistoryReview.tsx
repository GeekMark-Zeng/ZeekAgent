import { useId, useRef, useState } from "react";
import { visibleModelRef } from "../../../../../packages/client-core/providers/model-profiles";
import { nameOf, text, type RecordValue } from "../../../../../packages/client-core/records";
import { compactRequirement } from "../../../../../packages/client-core/hyperagent/requirement-text";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { WindowControls } from "../../WindowControls";
import { AppearanceSettings } from "../../AppearanceSettings";
import { useDialogPortal } from "../shared/overlay-suspension";
import { usePreferences } from "../../preferences";
import { ConnectionDialog } from "../shared/ConnectionDialog";
import { RecordedList, useRecordedList } from "./RecordedList";
import { RecordedSession } from "./RecordedSession";
import { RecordedHyper } from "./RecordedHyper";
import "./history.css";

const directories = {
  hyperagent: { label: "HyperAgent", icon: "hyperAgent", operation: "listHyperConversations" },
  sessions: { label: "Sessions", icon: "sessions", operation: "listSessions" },
  workspaces: { label: "Workspaces", icon: "folder", operation: "listWorkspaces" },
} as const;
type Directory = keyof typeof directories;

function SessionLink({ id, workspace, back }: { id: string; workspace: string; back: () => void }) {
  const t = useTranslation();
  const session = useQuery("getSession", { path: { session_id: id } });
  const matches = session.row.id === id && session.row.workspace_id === workspace;
  return (
    <>
      <Button className="history-back" icon="back" onClick={back}>
        {t("Back to HyperAgent")}
      </Button>
      {matches ? (
        <RecordedSession session={session.row} />
      ) : (
        <p className="history-note">{t(session.loaded ? "Session unavailable" : "Loading…")}</p>
      )}
    </>
  );
}

function Workspace({ workspace }: { workspace: RecordValue }) {
  const t = useTranslation();
  const [archived, setArchived] = useState(false);
  const sessions = useRecordedList("listSessions", {
    query: { workspace_id: text(workspace.id), archived },
  });
  const [selected, setSelected] = useState<RecordValue>();
  if (selected)
    return (
      <>
        <Button className="history-back" icon="back" onClick={() => setSelected(undefined)}>
          <span data-no-i18n>{nameOf(workspace)}</span>
        </Button>
        <RecordedSession session={selected} />
      </>
    );
  return (
    <section className="history-scroll history-overview">
      <h2 data-no-i18n>{nameOf(workspace)}</h2>
      <code data-no-i18n>{text(workspace.root_path)}</code>
      {text(workspace.description) && <p data-no-i18n>{text(workspace.description)}</p>}
      <div className="history-heading">
        <h3>{t("Sessions")}</h3>
        <ArchiveToggle active={archived} onChange={setArchived} />
      </div>
      <RecordedList source={sessions}>
        {(row) => <HistoryRow key={text(row.id)} row={row} onSelect={setSelected} />}
      </RecordedList>
    </section>
  );
}

function HistoryRow({
  row,
  selected,
  onSelect,
}: {
  row: RecordValue;
  selected?: boolean;
  onSelect: (row: RecordValue) => void;
}) {
  const { preferences } = usePreferences();
  const date = new Date(text(row.updated_at) || text(row.created_at));
  const label = text(row.topic) || nameOf(row);
  return (
    <button
      type="button"
      className="history-row"
      aria-current={selected || undefined}
      onClick={() => onSelect(row)}
      data-no-i18n
      data-tooltip={label}
    >
      <strong>{compactRequirement(label)}</strong>
      {Number.isFinite(date.getTime()) && (
        <time dateTime={date.toISOString()}>
          {date.toLocaleString(preferences.language, {
            dateStyle: "medium",
            timeStyle: "short",
          })}
        </time>
      )}
    </button>
  );
}

function ArchiveToggle({ active, onChange }: { active: boolean; onChange: (value: boolean) => void }) {
  return <IconButton icon="archive" label="Archived" aria-pressed={active} onClick={() => onChange(!active)} />;
}

function RecordedCoordinationSettings() {
  const t = useTranslation();
  const { row, loading, loaded, error } = useQuery("getHyperAgent");
  // The inspection service reports only a saved choice. Never resolve a
  // default model or use a live coordinator response to fill a missing value.
  const reviewed =
    !error &&
    row.model_reason === "read_only_review" &&
    row.model_status === "unavailable" &&
    row.dispatch_enabled === false &&
    row.effective_model_ref === null;
  const model = reviewed && row.model_source === "explicit" && text(row.coordinator_model_ref);
  const displayModel = visibleModelRef(model) || model;
  const inherited = reviewed && row.model_source === "user_default" && row.coordinator_model_ref === null;
  const fallback = !error && (!loaded || loading) ? "Loading…" : "Not reported";
  return (
    <dl className="history-settings history-coordinator" aria-label={t("Coordination settings")}>
      <div>
        <dt>{t("Saved coordination model")}</dt>
        <dd data-tooltip={model && displayModel !== model ? model : undefined}>
          {model ? <code data-no-i18n>{displayModel}</code> : t(inherited ? "User default" : fallback)}
        </dd>
      </div>
      {reviewed && (
        <div>
          <dt>{t("Review status")}</dt>
          <dd data-no-i18n data-tooltip="read_only_review">{t("Read only")}</dd>
        </div>
      )}
    </dl>
  );
}

function Browser({ directory }: { directory: Directory }) {
  const t = useTranslation();
  const { operation, label } = directories[directory];
  const [archived, setArchived] = useState(false);
  const [id, setId] = useState("");
  const [link, setLink] = useState<{ id: string; workspace: string }>();
  const list = useRecordedList(operation, archived ? { query: { archived: true } } : {});
  const selected = list.rows.find((row) => row.id === id) || list.rows[0];
  return (
    <div className="workspace-frame history-frame">
      <aside className="history-directory" aria-label={t(label)}>
        <div className="history-heading">
          <h2>{t(label)}</h2>
          {directory !== "hyperagent" && (
            <ArchiveToggle
              active={archived}
              onChange={(value) => {
                setId("");
                setArchived(value);
              }}
            />
          )}
        </div>
        <div className="history-scroll" key={String(archived)} tabIndex={directory === "hyperagent" ? 0 : undefined}>
          {directory === "hyperagent" && <RecordedCoordinationSettings />}
          <RecordedList source={list}>
            {(row) => (
              <HistoryRow
                key={text(row.id)}
                row={row}
                selected={selected === row}
                onSelect={(row) => {
                  setId(text(row.id));
                  setLink(undefined);
                }}
              />
            )}
          </RecordedList>
        </div>
      </aside>
      <main className="main-shell history-detail" key={text(selected?.id)}>
        {link ? (
          <SessionLink {...link} back={() => setLink(undefined)} />
        ) : !selected ? (
          <p className="history-note">{t(list.busy ? "Loading…" : "No records in this snapshot.")}</p>
        ) : directory === "hyperagent" ? (
          <RecordedHyper conversation={selected} openSession={setLink} />
        ) : directory === "workspaces" ? (
          <Workspace workspace={selected} />
        ) : (
          <RecordedSession session={selected} />
        )}
      </main>
    </div>
  );
}

function HistoryAppearance({ close }: { close: () => void }) {
  const panel = useRef<HTMLElement>(null);
  const title = useId();
  const portal = useDialogPortal(panel, close);
  const t = useTranslation();
  return portal(
    <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) close(); }}>
      <section ref={panel} className="modal wide" role="dialog" aria-modal="true" aria-labelledby={title}>
        <header>
          <h2 id={title}>{t("Appearance")}</h2>
          <IconButton icon="close" label="Close" data-autofocus onClick={close} />
        </header>
        <div className="modal-content">
          <AppearanceSettings />
        </div>
      </section>
    </div>,
  );
}

export default function HistoryReview() {
  const { connected, connectionError, showConnection, setShowConnection, notice } = useClient();
  const [directory, setDirectory] = useState<Directory>("sessions");
  const [appearance, setAppearance] = useState(false);
  return (
    <Localized>
      <div className="app desktop-window history-review">
        <header className="topbar" data-desktop-drag-region>
          <div className="frame-actions">
            <div className="brand-mark">
              <Glyph name="logo" size={32} />
              <span data-no-i18n>ZeekAgent</span>
            </div>
          </div>
          <span className="history-mode">
            <Glyph name="history" size={14} />
            Read-only history
          </span>
          <span className="topbar-spacer" />
          <div data-desktop-drag-region="false">
            <Button icon="database" onClick={() => setShowConnection(true)}>
              Service connection
            </Button>
          </div>
          <WindowControls onError={notice} />
        </header>
        <nav className="rail" aria-label="Main navigation">
          {(Object.keys(directories) as Directory[]).map((key) => (
            <button
              key={key}
              type="button"
              aria-label={directories[key].label}
              aria-current={directory === key ? "page" : undefined}
              className={directory === key ? "rail-link active" : "rail-link"}
              data-tooltip={directories[key].label}
              onClick={() => setDirectory(key)}
            >
              <Glyph name={directories[key].icon} weight={directory === key ? "fill" : "regular"} size={22} />
            </button>
          ))}
          <div className="rail-bottom">
            <IconButton icon="settings" className="rail-link" label="Settings" aria-haspopup="dialog"
              onClick={() => setAppearance(true)} />
          </div>
        </nav>
        {connected ? (
          <Browser directory={directory} key={directory} />
        ) : (
          <div className="workspace-frame">
            <p className="history-note" role="status">
              {connectionError?.message || "Connecting…"}
            </p>
          </div>
        )}
        {appearance && <HistoryAppearance close={() => setAppearance(false)} />}
        {showConnection && <ConnectionDialog />}
      </div>
    </Localized>
  );
}
