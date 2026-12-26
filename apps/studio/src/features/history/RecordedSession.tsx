import { memo, useId, useMemo, useState } from "react";
import { nameOf, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { permissionLabels } from "../../../../../packages/client-core/shared/permission-options";
import {
  conversationBlocks,
  conversationEntries,
  type ConversationEntry,
} from "../../../../../packages/client-core/conversation/conversation-activity";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { MarkdownMessage } from "../../MarkdownMessage";
import { ConversationMessage } from "../conversation/ConversationMessage";
import { CompactActivityGroup } from "../conversation/CompactActivityGroup";
import { MessageTime } from "../conversation/MessageFooter";
import { AssignmentDetails, instructionHeading } from "../shared/WorkspaceInstruction";
import { usePreferences } from "../../preferences";
import { CheckpointsPanel } from "../conversation/CheckpointsPanel";
import { FileChangeDetails } from "../changes/FileChangeDetails";
import { ChangedFileTree } from "../changes/ChangedFileTree";
import { useChangeOverview, type DeliveryChange } from "../changes/use-change-overview";
import { RecordedList, useRecordedList } from "./RecordedList";
import type { CheckpointTarget } from "../shared/use-checkpoint-details";
import "../changes/changes-panel.css";

export const ArchivedBubble = memo(function ArchivedBubble({
  role,
  content,
  at,
  instruction,
}: {
  role: string;
  content: string;
  at: string;
  instruction?: string;
}) {
  return (
    <ConversationMessage
      author={role === "user" ? "user" : "assistant"}
      footer={
        <footer className="history-footer">
          {instruction && <AssignmentDetails value={instruction} />}
          <MessageTime instant={at} />
        </footer>
      }
    >
      <div data-no-i18n>
        <MarkdownMessage text={content} inertLinks />
      </div>
    </ConversationMessage>
  );
});

function VisibleEntry({ entry }: { entry: ConversationEntry }) {
  if (entry.kind === "boundary") return null;
  if (entry.kind === "activity") {
    const items = entry.items.filter((step) => step.kind !== "reasoning");
    const questions = entry.operations.flatMap(({ call }) => {
      const prompt = call?.block.tool_name === "ask_user" && text(record(call.block.data).prompt);
      return call && prompt ? [{ prompt, at: text(call.message.created_at) }] : [];
    });
    return (
      <>
        {items.length > 0 && <CompactActivityGroup group={{ ...entry, items, closed: true }} />}
        {questions.map(({ prompt, at }, index) => (
          <ArchivedBubble key={index} role="assistant" content={prompt} at={at} />
        ))}
      </>
    );
  }
  const { blocks, message, instruction } = entry;
  const prose = (parts: RecordValue[]) =>
    parts
      .filter((block) => block.type === "text")
      .map((block) => text(block.text))
      .filter(Boolean)
      .join("\n\n");
  const role = text(message.role);
  const body = prose(blocks);
  if (!body || !["user", "assistant", "coordinator"].includes(role)) return null;
  const content = role === "coordinator" ? instructionHeading(body) || body : body;
  const details = instruction ? prose(conversationBlocks(instruction)) : body;
  return (
    <ArchivedBubble
      role={role}
      content={content}
      at={text(message.created_at)}
      instruction={details !== content ? details : undefined}
    />
  );
}

function SessionText({ session }: { session: string }) {
  const messages = useRecordedList("listMessages", { path: { session_id: session } });
  const rows = useMemo(() => conversationEntries(messages.rows), [messages.rows]);
  return (
    <div className="history-scroll history-transcript">
      <RecordedList source={{ ...messages, rows }}>
        {(entry) => <VisibleEntry key={entry.key} entry={entry} />}
      </RecordedList>
    </div>
  );
}

function ChangeFiles({ runId, target }: { runId: string; target?: DeliveryChange }) {
  const t = useTranslation();
  const [path, selectPath] = useState(target?.path);
  const [revision, setRevision] = useState(0);
  const overview = useChangeOverview("agent", runId, !target, true);
  const files = target?.files ?? overview.files;
  const selected = files.find((row) => row.path === path) || files[0];
  if (!target && overview.error)
    return (
      <div role="alert" className="history-note">
        {overview.error.message}
        <Button onClick={overview.refresh}>{t("Retry")}</Button>
      </div>
    );
  if (!selected)
    return (
      <p className="history-note">
        {t(!overview.loaded || overview.loading ? "Loading…" : "No recorded changes.")}
      </p>
    );
  return (
    <div className="change-review-layout">
      <aside className="change-tree-sidebar" aria-label={t("Changed files")}>
        <ChangedFileTree
          label="Files"
          files={files}
          selected={selected}
          onSelect={(file) => selectPath(text(file.path))}
          reveal={target}
        />
        {!target && overview.moreError && <p role="alert">{overview.moreError}</p>}
        {!target && overview.next !== undefined && (
          <Button disabled={overview.moreLoading} onClick={overview.loadMore}>
            {t("Load more")}
          </Button>
        )}
      </aside>
      <FileChangeDetails
        source="agent"
        key={text(selected.path)}
        identifier={runId}
        file={selected}
        checkpointId={target?.checkpointId}
        revision={target ? undefined : text(overview.row.revision)}
        observation={target ? revision : overview.data}
        refreshing={!target && overview.loading}
        onRefresh={() => (target ? setRevision((value) => value + 1) : overview.refresh())}
      />
    </div>
  );
}

function RunChanges({ session }: { session: string }) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const runs = useRecordedList("listSessionRuns", { path: { session_id: session } });
  const [selected, select] = useState("");
  const active = selected || text(runs.rows[0]?.id);
  return (
    <>
      <div className="history-runs history-scroll" aria-label={t("Tasks")}>
        <RecordedList source={runs}>
          {(row) => (
            <button
              className="history-row"
              key={text(row.id)}
              type="button"
              data-tooltip={text(row.id)}
              aria-pressed={active === row.id}
              onClick={() => select(text(row.id))}
            >
              <strong>{t(text(row.status))}</strong>
              <time>
                {text(row.created_at) && new Date(text(row.created_at)).toLocaleString(preferences.language)}
              </time>
            </button>
          )}
        </RecordedList>
      </div>
      {active && <ChangeFiles runId={active} key={active} />}
    </>
  );
}

const tabs = ["Messages", "Checkpoints", "Changes"] as const;
type Section = (typeof tabs)[number];

function SavedSessionSettings({ session }: { session: RecordValue }) {
  const t = useTranslation();
  const permission = text(session.permission_level);
  const mode = text(session.execution_mode);
  const label = Object.hasOwn(permissionLabels, permission) ? permissionLabels[permission] : undefined;
  const environment = mode === "trusted_local" ? "Trusted local" : mode === "isolated" ? "Isolated" : undefined;
  return (
    <dl className="history-settings history-session-settings" aria-label={t("Saved session settings")}>
      <div>
        <dt>{t("Saved permissions")}</dt>
        <dd data-no-i18n data-tooltip={label ? permission : undefined}>{t(label || "Not reported")}</dd>
      </div>
      <div>
        <dt>{t("Saved execution mode")}</dt>
        <dd data-no-i18n data-tooltip={environment ? mode : undefined}>{t(environment || "Not reported")}</dd>
      </div>
    </dl>
  );
}

export function RecordedSession({ session }: { session: RecordValue }) {
  const t = useTranslation();
  const id = useId();
  const sessionId = text(session.id);
  const [section, selectSection] = useState<Section>("Messages");
  const [target, setTarget] = useState<DeliveryChange>();
  const change = target?.checkpointId && target.sessionId === sessionId ? target : undefined;
  const reveal: CheckpointTarget | undefined = change?.checkpointId
    ? { runId: change.runId, sessionId, checkpointId: change.checkpointId }
    : undefined;
  return (
    <>
      <header className="history-heading">
        <h2 data-no-i18n data-tooltip={nameOf(session)}>
          {nameOf(session)}
        </h2>
        <div className="history-tabs" ref={bindTabIndicator} role="tablist" aria-label={t("Session")}>
          {tabs.map((tab, index) => (
            <button
              key={tab}
              id={id + tab}
              type="button"
              role="tab"
              aria-selected={tab === section}
              tabIndex={tab === section ? 0 : -1}
              aria-controls={id}
              onClick={() => selectSection(tab)}
              onKeyDown={(event) => {
                if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
                event.preventDefault();
                const to = tabs[(index + (event.key === "ArrowLeft" ? -1 : 1) + tabs.length) % tabs.length];
                selectSection(to);
                document.getElementById(id + to)?.focus();
              }}
            >
              {t(tab)}
            </button>
          ))}
        </div>
      </header>
      <SavedSessionSettings session={session} />
      <section id={id} role="tabpanel" aria-labelledby={id + section} className="history-body">
        {section === "Messages" && <SessionText session={sessionId} />}
        {section === "Checkpoints" && (
          <CheckpointsPanel
            sessionId={sessionId}
            reveal={reveal}
            onOpenChange={(file) => {
              setTarget(file);
              selectSection("Changes");
            }}
          />
        )}
        {section === "Changes" && (
          <div className="changes-panel">
            {change ? (
              <>
                <div className="history-scope">
                  <Glyph name="history" size={14} />
                  <span>{t("Checkpoint changes")}</span>
                  <Button onClick={() => setTarget(undefined)}>{t("All changes")}</Button>
                </div>
                <ChangeFiles runId={change.runId} target={change} />
              </>
            ) : (
              <RunChanges session={sessionId} />
            )}
          </div>
        )}
      </section>
    </>
  );
}
