import type { ServiceEvent } from "../bridge/protocol";
import { number, record, text, type RecordValue } from "./records";

export interface SessionActivity {
  sessionId: string;
  runId: string;
  status: string;
  version: number;
  generation: number;
  startedAt: string;
  unread: boolean;
}
const terminal = new Set(["succeeded", "failed", "cancelled"]);

export class SessionActivityRegistry {
  private entries = new Map<string, SessionActivity>();
  private listeners = new Set<() => void>();
  private viewed = "";
  private key = "";
  snapshot = (id: string) => this.entries.get(id);
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  useConnection(scope: string) {
    const key = `zeek-studio-session-activity:${scope}`;
    if (key === this.key) return;
    this.key = key;
    this.entries.clear();
    try {
      for (const value of JSON.parse(localStorage.getItem(key) || "[]").slice(
        0,
        500,
      )) {
        const row = record(value);
        if (text(row.sessionId) && text(row.runId) && text(row.status))
          this.entries.set(text(row.sessionId), {
            sessionId: text(row.sessionId),
            runId: text(row.runId),
            status: text(row.status),
            version: number(row.version),
            generation: number(row.generation),
            startedAt: text(row.startedAt),
            unread: row.unread === true,
          });
      }
    } catch {
      /* Storage is optional; live state still works. */
    }
    this.view(this.viewed);
    this.publish();
  }
  view(id: string) {
    this.viewed = id;
    const entry = this.entries.get(id);
    if (entry?.unread) {
      this.entries.set(id, { ...entry, unread: false });
      this.publish();
    }
  }
  pendingRun(id: string) {
    const entry = this.entries.get(id);
    return entry && !terminal.has(entry.status) ? entry.runId : "";
  }
  accept(event: ServiceEvent) {
    if (
      !event.session_id ||
      !event.run_id ||
      !["run.created", "run.status", "run.finished"].includes(event.type)
    )
      return;
    this.observe(
      {
        ...event.payload,
        id: event.run_id,
        session_id: event.session_id,
        generation: event.generation,
        created_at: event.timestamp,
      },
      true,
    );
  }
  observe(row: RecordValue, live = false) {
    const sessionId = text(row.session_id),
      runId = text(row.id),
      status = text(row.status);
    if (!sessionId || !runId || !status) return;
    const previous = this.entries.get(sessionId);
    const sameRun = previous?.runId === runId;
    const version = number(row.version),
      generation = number(row.generation);
    if (
      previous &&
      (sameRun
        ? generation < previous.generation || version < previous.version
        : text(row.created_at) < previous.startedAt)
    )
      return;
    const finished = terminal.has(status);
    const newResult =
      finished &&
      (live || !!previous) &&
      (!sameRun ||
        !terminal.has(previous.status) ||
        generation > previous.generation);
    const next: SessionActivity = {
      sessionId,
      runId,
      status,
      version,
      generation,
      startedAt: sameRun ? previous.startedAt : text(row.created_at),
      unread:
        sessionId !== this.viewed &&
        finished &&
        (newResult || (sameRun && previous.unread)),
    };
    if (JSON.stringify(next) === JSON.stringify(previous)) return;
    this.entries.delete(sessionId);
    this.entries.set(sessionId, next);
    if (this.entries.size > 500)
      this.entries.delete(this.entries.keys().next().value!);
    this.publish();
  }
  private publish() {
    if (this.key) {
      try {
        localStorage.setItem(
          this.key,
          JSON.stringify([...this.entries.values()]),
        );
      } catch {
        /* Do not block rendering when storage is unavailable. */
      }
    }
    for (const listener of this.listeners) listener();
  }
}
