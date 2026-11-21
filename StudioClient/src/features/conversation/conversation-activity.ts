import { record, records, text, type RecordValue } from "../../state/records";
import { retryNotice } from "./retry-activity";

export type ActivitySource = { message: RecordValue; block: RecordValue };
export type ToolActivity = {
  key: string;
  call?: ActivitySource;
  result?: ActivitySource;
};
export type ReasoningStep = ActivitySource & { kind: "reasoning"; key: string };
export type ActivityStep =
  | ReasoningStep
  | { kind: "tool"; key: string; operation: ToolActivity }
  | (ActivitySource & { kind: "retry"; key: string });
export type LiveActivity = {
  key: string;
  label: string;
  running: boolean;
  turnId: string;
  invocationId: string;
};
export type ActivityGroup = {
  kind: "activity";
  key: string;
  owner: string;
  closed: boolean;
  operations: ToolActivity[];
  items: ActivityStep[];
  live?: LiveActivity;
};
export type ConversationEntry =
  | ActivityGroup
  | {
      kind: "message";
      key: string;
      message: RecordValue;
      blocks: RecordValue[];
    }
  | { kind: "boundary"; key: string; messageId: string };

type GroupedOperation = { operation: ToolActivity; group: ActivityGroup };

/** Internal service reports remain in canonical history and the trace. */
export function conversationBlocks(message: RecordValue) {
  return records(message.content_blocks).filter(
    (block) =>
      !(
        message.role === "assistant" &&
        record(block.data).kind === "verification_summary"
      ) && !(block.type === "artifact" && !text(block.artifact_id)),
  );
}

function ownership(message: RecordValue) {
  const turn = text(message.turn_id);
  const invocation = text(message.invocation_id);
  // Missing ownership is not evidence that separate messages belong together.
  return JSON.stringify([
    text(message.session_id),
    turn,
    invocation,
    turn && invocation ? "" : text(message.id),
  ]);
}

/** Project canonical messages without changing their content or durable identities. */
export function conversationEntries(
  messages: RecordValue[],
  boundaryAfter: ReadonlySet<string> = new Set(),
  live?: LiveActivity,
): ConversationEntry[] {
  const entries: ConversationEntry[] = [];
  let group: ActivityGroup | undefined;
  let segmentOwner = "";
  const calls = new Map<string, GroupedOperation[]>();
  const canonical = new Map<string, GroupedOperation>();
  const closeGroup = () => {
    if (group) group.closed = true;
    group = undefined;
  };
  const reset = () => {
    closeGroup();
    segmentOwner = "";
    calls.clear();
    canonical.clear();
  };

  for (const message of messages) {
    const id = text(message.id);
    const blocks = conversationBlocks(message);
    const visible = blocks.filter(
      (block) =>
        !["tool_call", "tool_result", "reasoning"].includes(text(block.type)) &&
        (block.type !== "text" || text(block.text).trim().length > 0),
    );
    const protectedMessage =
      message.role === "user" ||
      message.role === "coordinator" ||
      (visible.length > 0 &&
        ["failed", "superseded"].includes(text(message.status))) ||
      visible.some(
        (block) =>
          ["image", "artifact"].includes(text(block.type)) ||
          record(block.data).kind === "delegation_summary",
      );

    const owner = ownership(message);
    if (owner !== segmentOwner || protectedMessage) {
      reset();
      segmentOwner = owner;
    }
    let body: RecordValue[] = [];
    let segment = 0;
    let toolSegments = 0;
    const currentGroup = (index: number, block: RecordValue): ActivityGroup => {
      if (!group) {
        group = {
          kind: "activity",
          key: toolSegments++
            ? `activity:${id}:${text(block.block_id) || index}`
            : `activity:${id}`,
          owner,
          closed: false,
          operations: [],
          items: [],
        };
        entries.push(group);
      }
      return group;
    };
    const flush = () => {
      if (!body.length) return;
      closeGroup();
      entries.push({
        kind: "message",
        key: segment++ ? `${id}:${text(body[0].block_id) || segment}` : id,
        message,
        blocks: body,
      });
      body = [];
    };
    for (const [index, block] of blocks.entries()) {
      if (retryNotice(message, block)) {
        flush();
        currentGroup(index, block).items.push({
          kind: "retry",
          key: `retry:${id}:${text(block.block_id) || index}`,
          message,
          block,
        });
      } else if (block.type === "reasoning") {
        flush();
        currentGroup(index, block).items.push({
          kind: "reasoning",
          key: `reasoning:${id}:${text(block.block_id) || index}`,
          message,
          block,
        });
      } else if (["tool_call", "tool_result"].includes(text(block.type))) {
        flush();
        const callId = text(block.tool_call_id);
        const key = JSON.stringify([owner, callId]);
        const identity = JSON.stringify([
          owner,
          id,
          text(block.block_id) || index,
          block.type,
        ]);
        let matched = canonical.get(identity);
        if (!matched && callId && block.type === "tool_result") {
          const candidates = calls.get(key) || [];
          for (let cursor = candidates.length - 1; cursor >= 0; cursor -= 1) {
            if (!candidates[cursor].operation.result) {
              matched = candidates[cursor];
              break;
            }
          }
        }
        if (!matched) {
          const target = currentGroup(index, block);
          matched = { operation: { key: identity }, group: target };
          target.operations.push(matched.operation);
          target.items.push({
            kind: "tool",
            key: identity,
            operation: matched.operation,
          });
        }
        canonical.set(identity, matched);
        if (block.type === "tool_call") {
          matched.operation.call = { message, block };
          if (callId) {
            const candidates = calls.get(key) || [];
            if (!candidates.includes(matched))
              calls.set(key, [...candidates, matched]);
          }
        } else matched.operation.result = { message, block };
      } else if (block.type !== "text" || text(block.text).trim()) {
        body.push(block);
      }
    }
    flush();
    if (protectedMessage) closeGroup();

    if (boundaryAfter.has(id)) {
      entries.push({ kind: "boundary", key: `boundary:${id}`, messageId: id });
      reset();
    }
  }
  if (live) {
    const tail = entries.at(-1);
    const last = tail?.kind === "activity" ? tail.items.at(-1) : undefined;
    const source =
      last?.kind === "tool"
        ? last.operation.call || last.operation.result
        : last;
    if (
      tail?.kind === "activity" &&
      !tail.closed &&
      source &&
      source.message.invocation_id === live.invocationId &&
      source.message.turn_id === live.turnId
    ) {
      tail.live = live;
    } else {
      entries.push({
        kind: "activity",
        key: live.key,
        owner: live.invocationId,
        closed: false,
        operations: [],
        items: [],
        live,
      });
    }
  }
  return entries;
}
