import { randomUUID } from "node:crypto";
import type { BridgeEvent } from "../../../packages/client-sdk/protocol";

export interface Delivery<T = BridgeEvent> { event: T; sequence: number; epoch: string }
export class AcknowledgedDelivery<T = BridgeEvent> {
  readonly epoch = randomUUID();
  private sequence = 0;
  private pending?: { sequence: number; finish: (accepted: boolean) => void };
  constructor(private emit: (value: Delivery<T>) => void, private stalled: () => void, private timeout = 15000) {}
  acknowledge(sequence: number, epoch: string) {
    if (this.pending?.sequence === sequence && epoch === this.epoch) this.pending.finish(true);
  }
  async send(event: T, signal: AbortSignal) {
    if (signal.aborted || this.pending) return false;
    return await new Promise<boolean>(resolve => {
      const sequence = ++this.sequence;
      const finish = (accepted: boolean) => {
        clearTimeout(timer); signal.removeEventListener("abort", abort);
        if (this.pending?.sequence === sequence) this.pending = undefined;
        resolve(accepted);
      };
      const abort = () => finish(false);
      const timer = setTimeout(() => { try { this.stalled(); } finally { finish(false); } }, this.timeout);
      this.pending = { sequence, finish };
      signal.addEventListener("abort", abort, { once: true });
      try { this.emit({ event, sequence, epoch: this.epoch }); }
      catch { finish(false); }
    });
  }
}
