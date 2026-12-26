import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import {
  number,
  record,
  records,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { contextAgentName } from "../../../../../packages/client-core/conversation/context-owners";
import { contextPreview, contextStatus } from "../../../../../packages/client-core/conversation/trace-context";
import {
  commandPresentation,
  messageActivityPending,
  toolPresentation,
} from "./tool-presentation";
import { retryLabel, retryNotice } from "../../../../../packages/client-core/conversation/retry-activity";
import { toolResultPresentation } from "../../../../../packages/client-core/conversation/tool-result-status";

export type TraceCategory =
  "input" | "context" | "reasoning" | "tool" | "response" | "retry";
export type TraceFilter = TraceCategory | "all";
export interface TraceRow {
  id: string;
  category: TraceCategory;
  title: string;
  preview: string;
  agent: string;
  invocationId: string;
  timestamp: string;
  status: string;
  messageId?: string;
  resultMessageId?: string;
  request?: RecordValue;
  result?: RecordValue;
  block?: RecordValue;
  message?: RecordValue;
  context?: RecordValue;
  events: ServiceEvent[];
}
export interface TraceInput {
  messages: RecordValue[];
  invocations: RecordValue[];
  run: RecordValue;
  events: ServiceEvent[];
  selectedInvocationId?: string;
  contexts?: RecordValue[];
  streamState?: string;
}

export const traceCategories: Record<TraceCategory, string> = {
  input: "Input",
  context: "Context assembly",
  reasoning: "Reasoning",
  tool: "Tool",
  response: "Response",
  retry: "Retry service request",
};

const statusLabels: Record<string, string> = {
  running: "Running",
  streaming: "Streaming",
  paused: "Run paused",
  succeeded: "Succeeded",
  success: "Succeeded",
  completed: "Completed",
  error: "Failed",
  failed: "Failed",
  cancelled: "Cancelled",
  superseded: "Superseded",
  unknown: "Unknown effect",
  unknown_effect: "Unknown effect",
  recovery_required: "Recovery required",
  pending: "Pending",
  waiting: "Waiting",
};

function concise(value: string): string {
  return value.slice(0, 1000).replace(/\s+/g, " ").trim().slice(0, 240);
}

function timestampValue(value: string): number {
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? timestamp : 0;
}

export function traceStatus(value: unknown): string {
  return statusLabels[text(value)] || text(value);
}

function blockPreview(block: RecordValue): string {
  const data = record(block.data);
  return concise(
    commandPresentation(data)?.preview ||
      text(data.path) ||
      text(data.query) ||
      text(block.text) ||
      text(block.artifact_id),
  );
}

function toolKey(invocationId: string, callId: string): string {
  return JSON.stringify([invocationId, callId]);
}

function lastMatch<T>(
  values: T[],
  predicate: (value: T) => boolean,
): T | undefined {
  for (let index = values.length - 1; index >= 0; index -= 1) {
    if (predicate(values[index])) return values[index];
  }
  return undefined;
}

function reasoningStatus(
  message: RecordValue,
  owner: RecordValue,
  run: RecordValue,
  streamState: string,
  lastBlock: boolean,
) {
  if (message.status !== "streaming" || !lastBlock)
    return lastBlock &&
      ["failed", "cancelled", "superseded"].includes(text(message.status))
      ? traceStatus(message.status)
      : "Completed";
  if (["disconnected", "failed", "reset_required"].includes(streamState))
    return "Run updates unavailable";
  if (["reconnecting", "recovering"].includes(streamState))
    return "Reconnecting to run updates";
  return messageActivityPending(message, run, owner, streamState)
    ? "Thinking..."
    : traceStatus(owner.status) || traceStatus(run.status) || "Interrupted";
}

function reasoningPreview(
  blocks: RecordValue[],
  index: number,
  status: string,
  translate: (value: string) => string,
) {
  if (status === "Thinking...") return translate(status);
  if (["Failed", "Cancelled", "Superseded", "Interrupted"].includes(status))
    return translate("Thinking interrupted");
  const actions: string[] = [];
  let response = false;
  for (const block of blocks.slice(index + 1)) {
    if (block.type === "reasoning") break;
    if (block.type === "tool_call")
      actions.push(
        translate(toolPresentation(text(block.tool_name) || "Tool", block)[0]),
      );
    else if (
      (block.type === "text" && text(block.text).trim()) ||
      ["image", "artifact"].includes(text(block.type))
    )
      response = true;
  }
  if (actions.length)
    return translate("Subsequent: {actions}").replace(
      "{actions}",
      actions.slice(0, 3).join(", ") + (actions.length > 3 ? ", ..." : ""),
    );
  return translate(
    response ? "Followed by a response" : "Expand to view the thinking record",
  );
}

export function buildTrace(
  {
    messages,
    invocations,
    run,
    events,
    selectedInvocationId = "",
    contexts = [],
    streamState = "",
  }: TraceInput,
  translate: (value: string) => string = (value) => value,
): TraceRow[] {
  const owners = new Map(invocations.map((item) => [text(item.id), item]));
  const inScope = (id: string) => {
    if (selectedInvocationId) return id === selectedInvocationId;
    if (!id) return true;
    const owner = owners.get(id);
    return !!owner && !owner.parent_id && owner.kind !== "subagent";
  };
  const agentName = (id: string) => {
    const owner = owners.get(id);
    if (id && !owner) return "Agent";
    return owner && (owner.parent_id || owner.kind === "subagent")
      ? contextAgentName(owner)
      : "Main Agent";
  };
  const latest = new Map<string, RecordValue>();
  messages.forEach((message, index) => {
    const key = text(message.id) || `anonymous-${index}`;
    const previous = latest.get(key);
    if (!previous || number(message.version) >= number(previous.version))
      latest.set(key, message);
  });
  const ordered = [...latest.values()]
    .filter((message) => inScope(text(message.invocation_id)))
    .sort(
      (left, right) =>
        timestampValue(text(left.created_at)) -
        timestampValue(text(right.created_at)),
    );
  const rows: TraceRow[] = [];
  const tools = new Map<string, TraceRow[]>();
  for (const message of ordered) {
    const invocationId = text(message.invocation_id);
    const blocks = records(message.content_blocks);
    blocks.forEach((block, index) => {
      const type = text(block.type);
      const retry = retryNotice(message, block);
      if (retry) {
        rows.push({
          id: `${text(message.id)}:${text(block.block_id) || index}`,
          category: "retry",
          title: "Retry service request",
          preview: retryLabel(retry, translate),
          agent: agentName(invocationId),
          invocationId,
          timestamp: text(message.created_at),
          messageId: text(message.id),
          status: "Retry scheduled",
          block,
          events: [],
        });
        return;
      }
      if (type === "text" && !text(block.text).trim()) return;
      const isTool = type === "tool_call" || type === "tool_result";
      const callId = text(block.tool_call_id);
      const key = callId ? toolKey(invocationId, callId) : "";
      const candidates = tools.get(key) || [];
      const presentation = type === "tool_result" ? toolResultPresentation(block) : undefined;
      const reason = presentation?.reason;
      const previous =
        type === "tool_result" && key
          ? lastMatch(candidates, (row) => !!row.request && !row.result)
          : undefined;
      if (previous) {
        previous.result = block;
        previous.resultMessageId = text(message.id);
        if (reason) previous.preview = concise(translate(reason));
        previous.status =
          traceStatus(presentation?.status) || "Result received";
        return;
      }
      const category: TraceCategory = isTool
        ? "tool"
        : type === "reasoning"
          ? "reasoning"
          : message.role === "user"
            ? "input"
            : "response";
      const name = text(block.tool_name);
      const row: TraceRow = {
        id: `${text(message.id)}:${text(block.block_id) || index}`,
        category,
        title: isTool
          ? toolPresentation(name || "Tool", block)[0]
          : type === "reasoning"
            ? "Thinking"
            : type === "image"
              ? "Image"
              : type === "artifact"
                ? "Artifact"
                : traceCategories[category],
        preview: reason ? concise(translate(reason)) : blockPreview(block),
        agent: agentName(invocationId),
        invocationId,
        timestamp: text(message.created_at),
        messageId: text(message.id),
        status:
          type === "reasoning"
            ? reasoningStatus(
                message,
                owners.get(invocationId) || {},
                run,
                streamState,
                index === blocks.length - 1,
              )
            : type === "tool_result"
              ? traceStatus(presentation?.status) || "Result received"
              : type === "tool_call"
                ? message.status === "failed"
                  ? "Failed"
                  : message.status === "streaming"
                    ? "Preparing"
                    : "Requested"
                : ["streaming", "failed", "superseded"].includes(
                      text(message.status),
                    )
                  ? traceStatus(message.status)
                  : "",
        events: [],
        ...(type === "tool_call"
          ? { request: block }
          : type === "tool_result"
            ? { result: block }
            : { block }),
        ...(type === "reasoning" ? { message } : {}),
      };
      if (type === "reasoning")
        row.preview = reasoningPreview(blocks, index, row.status, translate);
      rows.push(row);
      if (key) tools.set(key, [...candidates, row]);
    });
  }
  const contextVersions = new Map<string, RecordValue>();
  for (const context of contexts) {
    if (context.kind === "projection" || !inScope(text(context.invocation_id)))
      continue;
    const previous = contextVersions.get(text(context.id));
    if (!previous || number(context.version) > number(previous.version))
      contextVersions.set(text(context.id), context);
  }
  const limitedAttempts = new Set<string>();
  for (const context of contextVersions.values()) {
    const status = contextStatus(context);
    if (status === "Output limit reached" && text(context.attempt_id))
      limitedAttempts.add(
        JSON.stringify([text(context.invocation_id), text(context.attempt_id)]),
      );
    rows.push({
      id: `context:${text(context.id)}`,
      category: "context",
      title: "Context assembly",
      preview: concise(contextPreview(context, translate)),
      agent: agentName(text(context.invocation_id)),
      invocationId: text(context.invocation_id),
      timestamp: text(context.created_at),
      status,
      context,
      events: [],
    });
  }
  for (const row of rows) {
    if (
      row.category === "reasoning" &&
      limitedAttempts.has(
        JSON.stringify([row.invocationId, text(row.message?.attempt_id)]),
      )
    ) {
      row.status = "Output limit reached";
      row.preview = translate("Thinking interrupted");
    }
  }
  const seenEvents = new Set<string>();
  for (const event of [...events].sort(
    (left, right) => left.sequence - right.sequence,
  )) {
    if (seenEvents.has(event.event_id)) continue;
    seenEvents.add(event.event_id);
    const invocationId = text(event.invocation_id);
    if (
      !run.id ||
      event.run_id !== run.id ||
      !inScope(invocationId) ||
      event.type !== "tool.execution"
    )
      continue;
    const callId = text(event.payload.tool_call_id);
    const candidates = callId
      ? tools.get(toolKey(invocationId, callId))
      : undefined;
    const exact =
      event.attempt_id &&
      candidates?.find((row) =>
        [row.messageId, row.resultMessageId].some(
          (id) => !!id && latest.get(id)?.attempt_id === event.attempt_id,
        ),
      );
    const paired =
      event.type === "tool.execution" &&
      candidates &&
      (exact ||
        lastMatch(
          candidates,
          (row) =>
            timestampValue(row.timestamp) <= timestampValue(event.timestamp),
        ));
    if (paired) {
      paired.events.push(event);
      if (!paired.result)
        paired.status = traceStatus(event.payload.status) || paired.status;
      continue;
    }
    rows.push({
      id: `event:${event.event_id}`,
      category: "tool",
      title: toolPresentation(text(event.payload.tool_name) || "Tool")[0],
      preview: concise(
        text(event.payload.text) ||
          text(event.payload.reason) ||
          text(event.payload.phase),
      ),
      agent: agentName(invocationId),
      invocationId,
      timestamp: event.timestamp,
      status: traceStatus(event.payload.status),
      events: [event],
    });
  }
  for (const row of rows) {
    if (
      row.category !== "tool" ||
      row.result ||
      !["Running", "Preparing", "Requested"].includes(row.status)
    )
      continue;
    const owner = owners.get(row.invocationId);
    const ownerFinished = ["succeeded", "failed", "cancelled"].includes(
      text(owner?.status),
    );
    const runFinished =
      owner?.run_id === run.id &&
      ["succeeded", "failed", "cancelled"].includes(text(run.status));
    if (ownerFinished || runFinished) row.status = "No result recorded";
  }
  return rows.sort(
    (left, right) =>
      timestampValue(left.timestamp) - timestampValue(right.timestamp),
  );
}

export function filterTrace(
  rows: TraceRow[],
  category: TraceFilter,
  query: string,
  translate: (value: string) => string = (value) => value,
): TraceRow[] {
  const needle = query.trim().toLocaleLowerCase();
  return rows.filter((row) => {
    if (category !== "all" && row.category !== category) return false;
    if (!needle) return true;
    return [
      row.title,
      translate(row.title),
      row.preview,
      row.status,
      translate(row.status),
      row.agent,
      row.messageId,
      row.invocationId,
      row.request?.tool_name,
      row.result?.tool_name,
      row.block?.text,
      row.request?.text,
      row.result?.text,
      row.request?.data == null ? "" : JSON.stringify(row.request.data),
      row.result?.data == null ? "" : JSON.stringify(row.result.data),
      row.block?.data == null ? "" : JSON.stringify(row.block.data),
      row.context ? JSON.stringify(row.context) : "",
      row.events.length
        ? JSON.stringify(row.events.map((event) => event.payload))
        : "",
    ].some((value) => text(value).toLocaleLowerCase().includes(needle));
  });
}
