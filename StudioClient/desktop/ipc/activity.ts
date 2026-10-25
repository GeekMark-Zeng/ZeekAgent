import { validateIdentity } from "../transport/contract";
import { failure } from "../transport/errors";

export class ActivityRegistry {
  private active = new Map<string, AbortController>();
  private generation = 0;
  get epoch() {
    return this.generation;
  }
  begin(id: string) {
    validateIdentity(id);
    if (this.active.has(id))
      throw failure("request_active", "This request is already active.");
    if (this.active.size >= 128)
      throw failure(
        "desktop_busy",
        "Too many active desktop requests. Wait for pending operations.",
      );
    const controller = new AbortController();
    this.active.set(id, controller);
    return { controller, epoch: this.generation };
  }
  finish(id: string, controller: AbortController) {
    if (this.active.get(id) === controller) this.active.delete(id);
  }
  cancel(id: string) {
    validateIdentity(id);
    this.active.get(id)?.abort();
  }
  reset() {
    this.generation++;
    for (const active of this.active.values()) active.abort();
  }
  async run<T>(
    id: string,
    callback: (signal: AbortSignal, epoch: number) => Promise<T>,
  ) {
    const activity = this.begin(id);
    try {
      return await callback(activity.controller.signal, activity.epoch);
    } finally {
      this.finish(id, activity.controller);
    }
  }
}
