import { setTimeout as sleep } from "node:timers/promises";
import type { BridgeEvent, ServiceEvent } from "../../packages/client-sdk/protocol";
import { maxStreamBatch, type StreamMessage } from "../shared/stream-packet";
import { CoreClient } from "./http";
import { errorDetail, failure, networkError } from "./errors";
export type BatchSink = (events: readonly StreamMessage[]) => Promise<boolean>;
export type EventSink = (event: BridgeEvent) => Promise<boolean>;
export interface Subscription {
  subscription_id: string;
  session_id?: string;
  run_id?: string;
  workspace_id?: string;
  after?: string;
  exclude_deltas?: boolean;
}
export interface SseFrame {
  id?: string;
  event?: string;
  data: string;
  retry?: number;
}
export class SseDecoder {
  private readonly decoder = new TextDecoder("utf-8", {
    fatal: true,
    ignoreBOM: true,
  });
  private partialLine = "";
  private crSize: number | undefined;
  private started = false;
  private frame: SseFrame = { data: "" };
  private data: string[] = [];
  private size = 0;
  push(bytes: Uint8Array): SseFrame[] {
    const frames: SseFrame[] = [];
    let start = 0;
    for (let i = 0; i < bytes.length; i++) {
      const byte = bytes[i];
      // CR already ended a line. Charge an optional LF to that same frame, even across chunks.
      if (this.crSize !== undefined) {
        const previous = this.crSize;
        this.crSize = undefined;
        if (byte === 10) {
          this.checkSize(previous + 1);
          if (this.size) this.size++;
          start = i + 1;
          continue;
        }
      }
      if (byte !== 10 && byte !== 13) continue;
      this.size += i - start + 1;
      this.checkSize(this.size);
      if (byte === 13) this.crSize = this.size;
      const line =
        this.partialLine + this.decode(bytes.subarray(start, i), false);
      this.partialLine = "";
      this.acceptLine(line, frames);
      start = i + 1;
    }
    if (start < bytes.length) {
      this.size += bytes.length - start;
      this.checkSize(this.size);
      this.partialLine += this.decode(bytes.subarray(start), true);
    }
    return frames;
  }
  private decode(bytes: Uint8Array, stream: boolean) {
    try {
      return this.decoder.decode(bytes, { stream });
    } catch {
      throw failure("invalid_sse", "Invalid UTF-8 in service event.");
    }
  }
  private acceptLine(line: string, frames: SseFrame[]) {
    if (!this.started) {
      line = line.replace(/^\uFEFF/, "");
      this.started = true;
    }
    if (!line) {
      if (this.data.length)
        frames.push({ ...this.frame, data: this.data.join("\n") });
      this.frame = { data: "" };
      this.data = [];
      this.size = 0;
      return;
    }
    if (line.startsWith(":")) return;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "data") this.data.push(value);
    if (field === "id" && !value.includes("\0")) this.frame.id = value;
    if (field === "event") this.frame.event = value;
    if (field === "retry" && /^\d+$/.test(value))
      this.frame.retry = Number(value);
  }
  private checkSize(size: number) {
    if (size > 4 * 1024 * 1024)
      throw failure(
        "sse_frame_too_large",
        "The service event exceeds the stream frame limit.",
      );
  }
}

function serviceMessage(frame: SseFrame, input: Subscription): StreamMessage | undefined {
  let event: ServiceEvent;
  try {
    event = JSON.parse(frame.data);
  } catch {
    throw failure("invalid_sse", "Service event data was not JSON.");
  }
  if (!event || typeof event !== "object" || !frame.id) {
    throw failure("invalid_sse", "A persistent service event is missing its cursor or data.");
  }
  if (input.exclude_deltas && event.type?.endsWith(".delta")) return;
  return { type: "stream_event", subscription_id: input.subscription_id, cursor: frame.id, event };
}

// Only group complete frames already available in the same network read. A live
// event never waits for a timer or another read. Large frames travel alone.
function* deliveryGroups(frames: SseFrame[], input: Subscription, grouped: boolean) {
  let pending: StreamMessage[] = [];
  let last: SseFrame | undefined;
  let bytes = 0;
  for (const frame of frames) {
    const size = grouped ? Buffer.byteLength(frame.data) + Buffer.byteLength(frame.id ?? "") : 0;
    if (last && (!grouped || pending.length >= maxStreamBatch || bytes + size > 64 * 1024)) {
      yield { events: pending, last };
      pending = [];
      bytes = 0;
      last = undefined;
    }
    try {
      const message = serviceMessage(frame, input);
      if (message) pending.push(message);
    } catch (error) {
      // Give the consumer the valid prefix before reporting a malformed later frame.
      if (last) yield { events: pending, last };
      throw error;
    }
    last = frame;
    bytes += size;
  }
  if (last) yield { events: pending, last };
}

export async function subscribe(
  client: CoreClient,
  input: Subscription,
  signal: AbortSignal,
  sink: EventSink,
  batchSink?: BatchSink,
) {
  const group = batchSink && input.exclude_deltas && !input.workspace_id && !input.run_id && !input.session_id
    ? batchSink : undefined;
  let cursor = input.after;
  let delay = 500;
  const state = (name: string, error?: unknown) =>
    sink({
      type: "stream_state",
      subscription_id: input.subscription_id,
      state: name,
      ...(error ? { error: errorDetail(error) } : {}),
    });
  while (!signal.aborted) {
    let problem: unknown;
    try {
      const url = new URL(
        input.workspace_id
          ? `/api/v1/workspaces/${encodeURIComponent(input.workspace_id)}/file-events`
          : "/api/v1/events",
        client.endpoint,
      );
      if (input.session_id)
        url.searchParams.set("session_id", input.session_id);
      if (input.run_id) url.searchParams.set("run_id", input.run_id);
      if (input.exclude_deltas && !input.workspace_id)
        url.searchParams.set("exclude_deltas", "true");
      const response = await client.open(url, {
        signal,
        lane: "stream",
        headers: {
          accept: "text/event-stream",
          ...(cursor && !input.workspace_id ? { "Last-Event-ID": cursor } : {}),
        },
      });
      try {
        if (response.statusCode !== 200) await client.decode(response);
        if (!response.headers["content-type"]?.startsWith("text/event-stream"))
          throw failure(
            "invalid_sse",
            "The background service did not return live updates.",
          );
        if (!(await state("connected"))) return;
        const decoder = new SseDecoder();
        for await (const bytes of response) {
          signal.throwIfAborted();
          for (const { events, last } of deliveryGroups(decoder.push(bytes), input, !!group)) {
            signal.throwIfAborted();
            if (group && events.length > 1) {
              if (!(await group(events))) return;
            } else if (events.length && !(await sink(events[0]))) return;
            cursor = last.id;
            delay = Math.max(250, Math.min(last.retry ?? 500, 10000));
          }
        }
      } finally {
        response.destroy();
      }
    } catch (error) {
      problem = networkError(error, signal.aborted);
    }
    if (signal.aborted) break;
    if (problem) {
      const detail = errorDetail(problem);
      if (
        detail.status === 410 ||
        (!detail.retryable && detail.status !== 429)
      ) {
        await state(
          detail.status === 410 ? "reset_required" : "failed",
          problem,
        );
        return;
      }
    }
    if (!(await state("reconnecting", problem))) return;
    await sleep(delay, undefined, { signal }).catch(() => {});
    delay = Math.min(delay * 2, 10000);
  }
  await state("closed");
}
