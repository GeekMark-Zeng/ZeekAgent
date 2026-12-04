import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import {
  useClient,
  type ClientContext,
  type ConversationSource,
} from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import "./notifications.css";
import { OriginalReport } from "./WorkspaceReports";

export type NoticeFocus =
  | { kind: "target"; id: string }
  | { kind: "input"; id: string; revision: number }
  | { kind: "delivery"; id: string; revision: number };

export function useNoticeCounts() {
  const count = useQuery(
    "listHyperNotifications",
    { query: { limit: 0, include_reminder_count: true } },
  );
  const unread = count.loaded && !count.error ? number(count.row.unread_count) : 0;
  const reminders = typeof count.row.reminder_count === "number" ? Math.min(unread, count.row.reminder_count) : unread;
  return { unread, reminders };
}

const titles: Record<string, string> = {
  approval: "Approval requested",
  question: "Workspace question",
  workspace_choice: "Choose a workspace",
  blocked: "Workspace needs attention",
  stage: "Workspace results",
  final: "Delivery receipt",
  workspace_report: "Decision requested",
};
const states: Record<string, string> = {
  pending: "Awaiting action",
  resolved: "Resolved",
  unavailable: "Source unavailable",
  review_required: "Recovery review required",
};
const actions: Record<string, string> = {
  approval: "Review approval",
  question: "Open question",
  target: "Choose a workspace",
  run: "Open session",
  working_copy: "View workspace preparation",
};

export function openNoticeWorkspace(client: ClientContext, source: RecordValue) {
  const kind = text(source.kind);
  const workspace = text(source.workspace_id);
  const session = text(source.session_id);
  if (!workspace || !session) return;
  const reference = {
    id: text(source.id),
    version: number(source.version),
    runId: text(source.run_id),
    generation: number(source.generation),
  };
  let destination: ConversationSource | undefined;
  if (kind === "approval" || kind === "question")
    destination = { kind, ...reference };
  else if (kind === "message")
    destination = { kind, ...reference, digest: text(source.digest) };
  client.selectWorkspace(workspace);
  client.selectSession(session, destination);
}

function StageSources({ stage }: { stage: RecordValue }) {
  const t = useTranslation();
  const client = useClient();
  const page = useCoordinationPage(
    "listHyperNotificationSources",
    {},
    { notification_id: text(stage.id) },
  );
  return (
    <>
      <h3>{t("Workspace results")}</h3>
      <p className="hyper-muted" data-no-i18n>
        {text(stage.objective_title)}
      </p>
      <PageMessage page={page} empty="No workspace results." />
      <ul className="hyper-notice-list">
        {page.rows.map((row) => {
          const source = record(row.source);
          return (
            <li key={text(row.id)} className="hyper-result-source">
              {source.id ? (
                <button
                  className="text-button"
                  onClick={() => openNoticeWorkspace(client, source)}
                >
                  <Glyph name="chat" size={16} />
                  <strong data-no-i18n>{text(source.workspace_name)}</strong>
                  {t("Open final reply")}
                  <Glyph name="right" size={14} />
                </button>
              ) : (
                t(states[text(row.state)] || "Source unavailable")
              )}
              {!!source.label && <p data-no-i18n>{text(source.label)}</p>}
            </li>
          );
        })}
      </ul>
      <Pager page={page} />
    </>
  );
}

function StagePreview({ id }: { id: string }) {
  const page = useQuery("listHyperNotificationSources", {
    path: { notification_id: id }, query: { limit: 2 },
  });
  const sources = page.error ? [] : records(page.row.items).map(row => record(row.source))
    .filter(source => source.kind === "message" && source.workspace_name);
  if (!sources.length) return null;
  return <div className="hyper-stage-preview" data-no-i18n>
    {sources.map(source => <p key={text(source.id)}>
      <strong>{text(source.workspace_name)}</strong>
      {!!source.label && <span>{text(source.label)}</span>}
    </p>)}
  </div>;
}

type OpenObjective = (goal: string, focus: NoticeFocus) => void;
type NoticeFilter = "all" | "unread" | "pending";

function NoticeList({
  goal,
  filter,
  epoch,
  openStage,
  openObjective,
  showHistory,
}: {
  goal: string;
  filter: NoticeFilter;
  epoch: string;
  openStage: (row: RecordValue) => void;
  openObjective: OpenObjective;
  showHistory?: () => void;
}) {
  const t = useTranslation();
  const client = useClient();
  const page = useCoordinationPage("listHyperNotifications", {
    ...(showHistory && { limit: 3 }),
    ...(goal && { objective_id: goal }),
    ...(filter === "unread" && { unread_only: true }),
    ...(filter === "pending" && { pending_only: true }),
  });
  const { preferences } = usePreferences();
  const dateFormat = useMemo(
    () =>
      new Intl.DateTimeFormat(preferences.language, {
        dateStyle: "medium",
        timeStyle: "medium",
        hourCycle: "h23",
      }),
    [preferences.language],
  );
  const active = useRef(new Set<string>());
  const retries = useRef(new Map<string, string>());
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [pending, setPending] = useState<string[]>([]);
  const [error, setError] = useState("");
  async function acknowledge(row: RecordValue, open?: () => void) {
    const id = text(row.id),
      revision = number(row.semantic_revision);
    if (active.current.has(id)) return;
    setError("");
    if (number(row.read_revision) >= revision) {
      open?.();
      return;
    }
    active.current.add(id);
    setPending([...active.current]);
    const retry = JSON.stringify([id, revision]);
    const key = retries.current.get(retry) || crypto.randomUUID();
    retries.current.set(retry, key);
    try {
      await client.api.mutate("markHyperNotificationRead", {
        path: { notification_id: id },
        body: { database_epoch: epoch, semantic_revision: revision },
        headers: { "Idempotency-Key": key },
      });
      retries.current.delete(retry);
      if (mounted.current) open?.();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      void page.reload().catch(() => {});
    } finally {
      active.current.delete(id);
      setPending([...active.current]);
    }
  }
  const rows = showHistory ? page.rows.filter(row => row.objective_id === goal) : page.rows;
  const latestStage = showHistory && rows.find(row => row.purpose === "stage")?.id;
  if (showHistory && !rows.length && !error) return null;
  const content = (
    <>
      {error && (
        <p className="hyper-read-error" role="alert">
          {error}
        </p>
      )}
      {!showHistory && <PageMessage
        page={page}
        empty={
          filter === "pending"
            ? "No pending notifications."
            : filter === "unread"
            ? "No unread notifications."
            : "No coordination notifications yet."
        }
      />}
      <ul className="hyper-notice-list" aria-live={showHistory ? "polite" : undefined}>
        {rows.map((row) => {
          const id = text(row.id),
            purpose = text(row.purpose),
            state = text(row.state);
          const source = record(row.source),
            kind = text(source.kind);
          const isUnread =
              state !== "review_required" && number(row.read_revision) < number(row.semantic_revision);
          const taskChoice = kind === "target" && !!source.workspace_id;
          const title = t(taskChoice ? "Choose the original task" : titles[purpose]);
          const disabled = pending.includes(id);
          const published = text(row.published_at);
          const goalId = text(row.objective_id);
          let open: (() => void) | undefined;
          let action = t(actions[kind] || "Open session");
          if (purpose === "stage") {
            action =
              t("Workspace results") + " (" + number(row.source_count) + ")";
            open = () => openStage(row);
          } else if (purpose === "final") {
            action = t("Open delivery receipt");
            open = () =>
              openObjective(goalId, {
                kind: "delivery",
                id,
                revision: number(row.semantic_revision),
              });
          } else if (kind === "target") {
            if (taskChoice) action = title;
            open = () =>
              openObjective(goalId, { kind: "target", id: text(source.id) });
          } else if (kind === "workspace_report") {
            action = t("Open workspace report");
            open = () => openStage(row);
          } else if (source.session_id) {
            open = () => openNoticeWorkspace(client, source);
          }
          return (
            <li key={id} data-unread={isUnread}>
              <div className="hyper-notice-content">
                <header>
                  <strong>{title}</strong>
                  {states[state] && <small>{t(states[state])}</small>}
                  <time dateTime={published}>
                    {dateFormat.format(new Date(published))}
                  </time>
                </header>
                {(!showHistory || !!source.workspace_name) && <p className="hyper-notice-origin" data-no-i18n>
                  {!!source.workspace_name && (
                    <span className="hyper-notice-workspace">
                      {text(source.workspace_name)}
                    </span>
                  )}
                  {!showHistory && <span
                    className="hyper-notice-objective"
                    title={text(row.objective_title)}
                  >
                    {text(row.objective_title)}
                  </span>}
                </p>}
                {!!source.label && (
                  <p className="hyper-notice-subject" data-no-i18n>
                    {text(source.label)}
                  </p>
                )}
                {id === latestStage && <StagePreview id={id} />}
                <div className="hyper-notice-actions">
                  {open && state !== "review_required" && (
                    <button
                      className="text-button"
                      disabled={disabled}
                      onClick={() => void acknowledge(row, open)}
                    >
                      {action}
                      <Glyph name="right" size={13} />
                    </button>
                  )}
                  {purpose === "final" &&
                    state === "recorded" &&
                    number(row.source_count) > 0 && (
                      <button
                        className="text-button"
                        disabled={disabled}
                        onClick={() =>
                          void acknowledge(row, () => openStage(row))
                        }
                      >
                        {t("Workspace results")} ({number(row.source_count)})
                      </button>
                    )}
                  {isUnread && (
                    <button
                      className="text-button"
                      disabled={disabled}
                      onClick={() => void acknowledge(row)}
                    >
                      {t("Mark as read")}
                    </button>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      {!showHistory && <Pager page={page} />}
    </>
  );
  if (!showHistory) return content;
  return <section className="hyper-inline-reports" aria-label={t("HyperAgent updates")}>
    <header className="hyper-inline-reports-header">
      <Glyph name="tower" size={15} />
      <strong>{t("HyperAgent updates")}</strong>
      <button type="button" className="text-button" onClick={showHistory}>{t("Notification history")}</button>
    </header>
    {content}
  </section>;
}

export function ObjectiveNoticeUpdates({
  goal, epoch, openStage, openObjective, showHistory,
}: {
  goal: string;
  epoch: string;
  openStage: (row: RecordValue) => void;
  openObjective: OpenObjective;
  showHistory: () => void;
}) {
  return <NoticeList goal={goal} epoch={epoch} filter="unread" openStage={openStage}
    openObjective={openObjective} showHistory={showHistory} />;
}

export function NotificationInbox({
  goal,
  epoch,
  openObjective,
  stage,
  setStage,
  close,
}: {
  goal: string;
  epoch: string;
  openObjective: OpenObjective;
  stage: RecordValue | null;
  setStage: (row: RecordValue | null) => void;
  close: () => void;
}) {
  const t = useTranslation();
  const [filter, setFilter] = useState<NoticeFilter>("all");
  const [onlyGoal, setOnlyGoal] = useState(false);
  return (
    <section
      className="hyper-notice-inbox"
      aria-label={t("Coordination notifications")}
      tabIndex={-1}
    >
      <header className="hyper-notice-heading">
        {stage ? (
          <IconButton
            icon="back"
            label="Back to notifications"
            onClick={() => setStage(null)}
          />
        ) : (
          <Glyph name="bell" />
        )}
        <h2>{t("Coordination notifications")}</h2>
        <IconButton icon="close" label="Close notifications" onClick={close} />
      </header>
      {stage ? (
        stage.purpose === "workspace_report"
          ? <OriginalReport key={text(stage.id)} goal={text(stage.objective_id)} goalTitle={text(stage.objective_title)}
              source={record(stage.source)} showReview/>
          : <StageSources stage={stage} />
      ) : (
        <>
          <div className="hyper-notice-filters">
            <Button aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
              {t("All notifications")}
            </Button>
            <Button aria-pressed={filter === "unread"} onClick={() => setFilter("unread")}>
              {t("Unread")}
            </Button>
            <Button aria-pressed={filter === "pending"} onClick={() => setFilter("pending")}>
              {t("Awaiting action")}
            </Button>
            {goal && (
              <label>
                <input
                  type="checkbox"
                  checked={onlyGoal}
                  onChange={(e) => setOnlyGoal(e.target.checked)}
                />
                {t("Current objective only")}
              </label>
            )}
          </div>
          <NoticeList
            key={JSON.stringify([onlyGoal && goal, filter])}
            goal={onlyGoal ? goal : ""}
            filter={filter}
            epoch={epoch}
            openStage={setStage}
            openObjective={openObjective}
          />
        </>
      )}
    </section>
  );
}
