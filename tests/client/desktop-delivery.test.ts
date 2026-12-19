import { afterEach, expect, it, vi } from "vitest";
import { AcknowledgedDelivery, type Delivery } from "../../apps/desktop/ipc/delivery";
const event = { type: "stream_state" as const, subscription_id: "test", state: "connected" };
afterEach(() => vi.useRealTimers());

it("waits for a matching acknowledgement and never queues a second unconsumed event", async () => {
  let value!: Delivery; const signal = new AbortController().signal;
  const channel = new AcknowledgedDelivery(item => { value = item; }, vi.fn());
  let accepted = false; const first = channel.send(event, signal).then(value => accepted = value);
  channel.acknowledge(value.sequence, "old-epoch"); await Promise.resolve(); expect(accepted).toBe(false);
  expect(await channel.send(event, signal)).toBe(false);
  channel.acknowledge(value.sequence, value.epoch); await first; expect(accepted).toBe(true);
});

it("rejects stale acknowledgements when the same subscription identity is reused", async () => {
  let first!: Delivery; let second!: Delivery;
  const signal = new AbortController();
  const a = new AcknowledgedDelivery(value => { first = value; }, vi.fn());
  const b = new AcknowledgedDelivery(value => { second = value; }, vi.fn());
  const pendingA = a.send(event, signal.signal); const pendingB = b.send(event, signal.signal);
  expect(first.epoch).not.toBe(second.epoch);
  b.acknowledge(first.sequence, first.epoch);
  a.acknowledge(first.sequence, first.epoch);
  expect(await pendingA).toBe(true);
  signal.abort(); expect(await pendingB).toBe(false);
});

it("ends a stalled delivery once and releases the pending slot", async () => {
  vi.useFakeTimers(); const stalled = vi.fn();
  const channel = new AcknowledgedDelivery(() => {}, stalled, 100);
  const pending = channel.send(event, new AbortController().signal);
  await vi.advanceTimersByTimeAsync(100);
  expect(await pending).toBe(false); expect(stalled).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
});
