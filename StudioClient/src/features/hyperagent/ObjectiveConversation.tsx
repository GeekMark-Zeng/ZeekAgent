import { useEffect, useRef, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { CoordinatorModel } from "./CoordinatorModel";
import { PlanReceipt, planStatus } from "./PlanReceipt";

type Draft = { text: string; key: string };
const volatileDrafts = new Map<string, Draft>();

function readDraft(slot: string): Draft {
  const active = volatileDrafts.get(slot);
  if (active) return active;
  const fallback = { text: "", key: "" };
  try {
    const value = record(JSON.parse(localStorage.getItem(slot) ?? "null"));
    return typeof value.text === "string" && typeof value.key === "string"
      ? { text: value.text, key: value.key }
      : fallback;
  } catch {
    return fallback;
  }
}

function saveDraft(slot: string, value: Draft, persist = true) {
  if (value.text) volatileDrafts.set(slot, value);
  else volatileDrafts.delete(slot);
  if (!persist) return;
  try {
    if (value.text) localStorage.setItem(slot, JSON.stringify(value));
    else localStorage.removeItem(slot);
  } catch {
    /* Window storage may be unavailable. Keep the active draft in memory. */
  }
}

export function InputHistory({
  id,
  onLatest,
}: {
  id: string;
  onLatest: number;
}) {
  const [previous, setPrevious] = useState<string[]>([]);
  const cursor = previous.at(-1);
  const { api } = useClient();
  const options = {
    path: { objective_id: id },
    query: { limit: 30, ...(cursor && { cursor }) },
  };
  const page = useQuery("listHyperObjectiveInputs", options);
  const queryKey = api.key("listHyperObjectiveInputs", options);
  useEffect(
    () => () => api.evict("listHyperObjectiveInputs", options),
    [api, queryKey],
  );
  useEffect(() => {
    setPrevious([]);
  }, [onLatest]);
  if (page.error)
    return <QueryError message={page.error.message} retry={page.reload} />;
  const next = text(page.row.next_cursor);
  return (
    <Localized>
      <>
        {(next || previous.length > 0) && (
          <div className="hyper-page-links">
            {next && (
              <Button
                icon="history"
                onClick={() => setPrevious([...previous, next])}
              >
                Older messages
              </Button>
            )}
            {previous.length > 0 && (
              <Button
                icon="down"
                onClick={() => setPrevious(previous.slice(0, -1))}
              >
                Newer messages
              </Button>
            )}
          </div>
        )}
        {!page.loaded && (
          <p className="hyper-muted" role="status">
            Loading…
          </p>
        )}
        {[...page.rows].reverse().map((row) => (
          <article key={text(row.id)} className="hyper-message">
            <header>
              <strong>You</strong>
              <span>{deliveryLabel(text(row.delivery_state))}</span>
            </header>
            <p data-no-i18n>{text(row.text)}</p>
            <PlanReceipt receipt={record(row.planning)} />
          </article>
        ))}
      </>
    </Localized>
  );
}

function deliveryLabel(state: string) {
  if (state === "pending") return "Awaiting coordination";
  if (state === "held") return "On hold";
  if (state === "cancelled") return "Cancelled";
  return planStatus(state) || state;
}

export function QueryError({
  message,
  retry,
}: {
  message: string;
  retry: () => Promise<unknown>;
}) {
  return (
    <div className="hyper-read-error" role="alert">
      <span>{message}</span>
      <Button icon="refresh" onClick={() => void retry().catch(() => {})}>
        Retry
      </Button>
    </div>
  );
}

export function ObjectiveConversation({
  id,
  scope,
  epoch,
  detail,
  canSend,
  select,
}: {
  id: string;
  scope: string;
  epoch: string;
  detail: RecordValue;
  canSend: boolean;
  select: (id: string) => void;
}) {
  const { api } = useClient();
  const t = useTranslation();
  const slot = JSON.stringify(["zeek-hyper-draft", scope, epoch, id]);
  const [draft, setDraft] = useState(() => readDraft(slot));
  const [sending, setSending] = useState(false);
  const [savingModel, setSavingModel] = useState(false);
  const [error, setError] = useState("");
  const [latest, setLatest] = useState(0);
  const alive = useRef(true),
    busy = useRef(false);
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    alive.current = true;
    const flush = () => {
      const value = volatileDrafts.get(slot);
      if (value) saveDraft(slot, value);
    };
    window.addEventListener("pagehide", flush);
    return () => {
      alive.current = false;
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, [slot]);
  useEffect(() => {
    if (log.current && (sending || latest))
      log.current.scrollTop = log.current.scrollHeight;
  }, [sending, latest]);
  function update(value: Draft, persist = false) {
    setDraft(value);
    saveDraft(slot, value, persist || !value.text);
  }
  async function submit() {
    if (busy.current || !canSend || savingModel || !draft.text.trim()) return;
    const submission = {
      text: draft.text,
      key: draft.key || crypto.randomUUID(),
    };
    busy.current = true;
    update(submission, true);
    setSending(true);
    setError("");
    try {
      const response = await api.mutate(
        id ? "submitHyperObjectiveInput" : "createHyperObjective",
        {
          ...(id && { path: { objective_id: id } }),
          headers: { "Idempotency-Key": submission.key },
          body: { database_epoch: epoch, text: submission.text },
        },
      );
      const accepted = record(response.data);
      const identity = text(accepted.objective_id);
      if (!identity || !text(accepted.input_id) || (id && identity !== id))
        throw Error("Invalid objective receipt.");
      if (readDraft(slot).key === submission.key)
        saveDraft(slot, { text: "", key: "" });
      if (alive.current) {
        setDraft({ text: "", key: "" });
        if (!id) select(identity);
        else setLatest((value) => value + 1);
      }
    } catch (failure) {
      if (alive.current)
        setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      busy.current = false;
      if (alive.current) setSending(false);
    }
  }
  return (
    <Localized>
      <section
        className="hyper-dialogue"
        aria-label={t("Objective conversation")}
      >
        <div
          ref={log}
          className="hyper-message-scroll"
          role="log"
          aria-live="polite"
        >
          {id ? (
            <InputHistory id={id} onLatest={latest} />
          ) : (
            !sending && (
              <div className="hyper-intro">
                <Glyph name="tower" size={34} />
                <h2>New objective</h2>
                <p>What should the workspace agents work on together?</p>
              </div>
            )
          )}
          {sending && (
            <article className="hyper-message hyper-pending">
              <header>
                <strong>You</strong>
                <span>Submitting…</span>
              </header>
              <p data-no-i18n>{draft.text}</p>
            </article>
          )}
        </div>
        <form
          className="hyper-composer"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          {error && (
            <div role="alert" className="hyper-read-error">
              <span>{error}</span>
              <Button
                type="submit"
                disabled={!canSend || sending}
                icon="refresh"
              >
                Retry submission
              </Button>
            </div>
          )}
          <textarea
            aria-label={t("Message HyperAgent")}
            placeholder={t("Message HyperAgent")}
            rows={3}
            disabled={!canSend || sending}
            value={draft.text}
            onChange={(e) => {
              setError("");
              update({ text: e.target.value, key: "" });
            }}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void submit();
              }
            }}
          />
          <footer>
            <span>
              <Glyph name="tower" size={15} />
              HyperAgent
            </span>
            <CoordinatorModel onSaving={setSavingModel} />
            <IconButton
              type="submit"
              icon="send"
              label="Send message"
              disabled={
                !canSend || sending || savingModel || !draft.text.trim()
              }
            />
          </footer>
        </form>
        {detail.intent === "stopped" && (
          <p className="hyper-muted hyper-stopped">
            This objective was stopped.
          </p>
        )}
      </section>
    </Localized>
  );
}
