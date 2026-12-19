import { record, records, text } from "./records";
export interface TrackedJob {
  id: string;
  kind: string;
  status: string;
  version: number;
  updatedAt: string;
}
const activeStatuses = new Set(["queued", "running", "cancelling", "waiting_approval"]);
const jobStatuses = new Set([...activeStatuses, "succeeded", "failed", "cancelled", "recovery_required"]);

export const isActiveJob = (job: TrackedJob) => activeStatuses.has(job.status);

export class JobRegistry {
  private jobs: TrackedJob[] = [];
  private internalJobs = new Set<string>();
  private restored = new WeakSet<TrackedJob>();
  private listeners = new Set<() => void>();
  private key = "";
  snapshot = () => this.jobs;
  knowsKind = (id: string) =>
    this.internalJobs.has(id) ||
    this.jobs.some((job) => job.id === id && job.kind !== "Background job");
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  markInterrupted() {
    this.restored = new WeakSet(this.jobs.filter(job => isActiveJob(job) || job.status === "recovery_required"));
  }
  needsRefresh = (job: TrackedJob) => this.restored.has(job);

  useConnection(endpoint: string) {
    const key = `zeek-studio-jobs:${endpoint}`;
    if (key === this.key) return;
    this.key = key;
    this.internalJobs.clear();
    try {
      this.jobs = JSON.parse(localStorage.getItem(key) || "[]")
        .filter(
          (row: TrackedJob) =>
            typeof row.id === "string" && row.kind !== "session_delete",
        )
        .slice(0, 200);
    } catch {
      this.jobs = [];
    }
    this.markInterrupted();
    this.publish();
  }
  private publish() {
    if (this.key)
      try {
        localStorage.setItem(this.key, JSON.stringify(this.jobs));
      } catch {}
    for (const listener of this.listeners) listener();
  }
  observe(value: unknown) {
    const row = record(value);
    // A working copy or approval can point at a job without reporting its state.
    const isJob = !!row.kind && Object.hasOwn(row, "attempts");
    const isAccepted = !row.id && jobStatuses.has(text(row.status));
    const id = isJob ? text(row.id) || text(row.job_id) : isAccepted ? text(row.job_id) : "";
    if (id) {
      if (row.kind === "session_delete") this.internalJobs.add(id);
      if (this.internalJobs.has(id)) {
        if (this.jobs.some((job) => job.id === id)) {
          this.jobs = this.jobs.filter((job) => job.id !== id);
          this.publish();
        }
        return;
      }
      const previous = this.jobs.find((job) => job.id === id);
      const version = typeof row.version === "number" ? row.version : 0;
      if (!previous || version >= previous.version) {
        if (previous && (isJob || version > 0)) this.restored.delete(previous);
        const next = {
          id,
          kind: isJob ? text(row.kind) : previous?.kind || "Background job",
          status: text(row.status, previous?.status || "queued"),
          version,
          updatedAt: text(
            row.updated_at,
            previous?.updatedAt || new Date().toISOString(),
          ),
        };
        if (JSON.stringify(next) !== JSON.stringify(previous)) {
          this.jobs = [next, ...this.jobs.filter((job) => job.id !== id)].slice(
            0,
            200,
          );
          this.publish();
        }
      }
    }
    for (const item of records(row.items)) this.observe(item);
    if (row.kind === "job") this.observe(row.data);
  }
}
