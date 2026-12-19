import { validateIdentity } from "../transport/contract";
import { cancelled, failure } from "../transport/errors";
import {
  queueTimeoutMs,
  transportCapacity,
  type TransportLane,
} from "../transport/capacity";

interface Activity {
  controller: AbortController;
  epoch: number;
  lane: TransportLane;
}
interface Pending {
  id: string;
  activity: Activity;
  resolve: (activity: Activity) => void;
  reject: (error: unknown) => void;
  timer: ReturnType<typeof setTimeout>;
}

export class ActivityRegistry {
  private active = new Map<string, Activity>();
  private pending = new Map<string, Pending>();
  private generation = 0;
  get epoch() {
    return this.generation;
  }
  private available(lane: TransportLane) {
    let count = 0;
    for (const entry of this.active.values()) if (entry.lane === lane) count++;
    return count < transportCapacity[lane].active;
  }
  private create(id: string, lane: TransportLane): Activity {
    validateIdentity(id);
    if (this.active.has(id) || this.pending.has(id))
      throw failure("request_active", "This request is already active.");
    return { controller: new AbortController(), epoch: this.generation, lane };
  }
  private busy(lane: TransportLane) {
    return failure(
      "desktop_busy",
      "Desktop request capacity is busy. Try again after pending work finishes.",
      {
        details: { lane, ...transportCapacity[lane] },
      },
    );
  }
  begin(id: string, lane: TransportLane = "normal") {
    const activity = this.create(id, lane);
    if (!this.available(lane)) throw this.busy(lane);
    this.active.set(id, activity);
    return activity;
  }
  private acquire(id: string, lane: TransportLane): Promise<Activity> {
    const activity = this.create(id, lane);
    if (this.available(lane)) {
      this.active.set(id, activity);
      return Promise.resolve(activity);
    }
    let count = 0;
    for (const entry of this.pending.values())
      if (entry.activity.lane === lane) count++;
    if (count >= transportCapacity[lane].queued) throw this.busy(lane);
    return new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => this.rejectPending(id, this.busy(lane)),
        queueTimeoutMs,
      );
      this.pending.set(id, { id, activity, resolve, reject, timer });
    });
  }
  private rejectPending(id: string, error: unknown) {
    const entry = this.pending.get(id);
    if (!entry) return;
    this.pending.delete(id);
    clearTimeout(entry.timer);
    entry.activity.controller.abort();
    entry.reject(error);
  }
  finish(id: string, controller: AbortController) {
    const activity = this.active.get(id);
    if (!activity || activity.controller !== controller) return;
    this.active.delete(id);
    for (const entry of this.pending.values()) {
      if (entry.activity.lane !== activity.lane) continue;
      this.pending.delete(entry.id);
      clearTimeout(entry.timer);
      this.active.set(entry.id, entry.activity);
      entry.resolve(entry.activity);
      break;
    }
  }
  cancel(id: string) {
    validateIdentity(id);
    this.rejectPending(id, cancelled());
    this.active.get(id)?.controller.abort();
  }
  reset() {
    this.generation++;
    for (const id of this.pending.keys()) this.rejectPending(id, cancelled());
    // Running work retains its slot until settled; cancellation is not completion.
    for (const entry of this.active.values()) entry.controller.abort();
  }
  async run<T>(
    id: string,
    callback: (signal: AbortSignal, epoch: number) => Promise<T>,
    lane: TransportLane = "normal",
  ) {
    const activity = await this.acquire(id, lane);
    try {
      if (activity.controller.signal.aborted || activity.epoch !== this.epoch)
        throw cancelled();
      const result = await callback(activity.controller.signal, activity.epoch);
      if (activity.controller.signal.aborted || activity.epoch !== this.epoch)
        throw cancelled();
      return result;
    } finally {
      this.finish(id, activity.controller);
    }
  }
}
