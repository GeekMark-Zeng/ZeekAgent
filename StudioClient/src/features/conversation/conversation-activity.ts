import { record, records, text, type RecordValue } from "../../state/records";

export type ActivitySource = { message: RecordValue; block: RecordValue };
export type ToolActivity = {
  key: string;
  call?: ActivitySource;
  result?: ActivitySource;
};
export type ActivityGroup = {
  kind: "activity";
  key: string;
  owner: string;
  startedAt: number;
  operations: ToolActivity[];
  commentary: RecordValue[];
};
export type ConversationEntry =
  | ActivityGroup
  | { kind: "message"; key: string; message: RecordValue }
  | { kind: "boundary"; key: string; messageId: string };

type GroupedOperation = { operation: ToolActivity; group: ActivityGroup };

const groupWindowMs = 30_000;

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

export function activityFailed(activity: ToolActivity) {
  return [activity.call, activity.result].some(
    (source) =>
      !!source &&
      (source.message.status === "failed" ||
        ["error", "failed"].includes(text(record(source.block.data).status))),
  );
}

/** Project canonical messages without changing their content or durable identities. */
export function conversationEntries(
  messages: RecordValue[],
  boundaryAfter: ReadonlySet<string> = new Set(),
): ConversationEntry[] {
  const entries: ConversationEntry[] = [];
  let group: ActivityGroup | undefined;
  let segmentOwner = "";
  const calls = new Map<string, GroupedOperation[]>();
  const canonical = new Map<string, GroupedOperation>();
  const reset = () => {
    group = undefined;
    segmentOwner = "";
    calls.clear();
    canonical.clear();
  };

  for (const message of messages) {
    const id = text(message.id);
    const blocks = records(message.content_blocks);
    const tools = blocks.flatMap((block, index) =>
      ["tool_call", "tool_result"].includes(text(block.type))
        ? [{ block, index }]
        : [],
    );
    const visible = blocks.filter(
      (block) =>
        !["tool_call", "tool_result", "reasoning"].includes(text(block.type)),
    );
    const protectedMessage =
      message.role === "user" ||
      (visible.length > 0 &&
        ["failed", "superseded"].includes(text(message.status))) ||
      visible.some(
        (block) =>
          ["image", "artifact"].includes(text(block.type)) ||
          ["verification_summary", "delegation_summary"].includes(
            text(record(block.data).kind),
          ),
      );

    if ((!tools.length && visible.length > 0) || protectedMessage) {
      reset();
      if (visible.length)
        entries.push({
          kind: "message",
          key: id,
          message: tools.length
            ? { ...message, content_blocks: visible }
            : message,
        });
    }

    if (tools.length) {
      const owner = ownership(message);
      if (owner !== segmentOwner) {
        reset();
        segmentOwner = owner;
      }
      const timestamp = Date.parse(text(message.created_at));
      let commentaryGroup: ActivityGroup | undefined;
      for (const { block, index } of tools) {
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
          if (
            !group ||
            (group.key !== `activity:${id}` &&
              (!Number.isFinite(timestamp) ||
                !Number.isFinite(group.startedAt) ||
                timestamp < group.startedAt ||
                timestamp - group.startedAt > groupWindowMs))
          ) {
            group = {
              kind: "activity",
              key: `activity:${id}`,
              owner,
              startedAt: timestamp,
              operations: [],
              commentary: [],
            };
            entries.push(group);
          }
          matched = { operation: { key: identity }, group };
          group.operations.push(matched.operation);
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
        commentaryGroup ||= matched.group;
      }
      if (!protectedMessage && visible.length && commentaryGroup)
        commentaryGroup.commentary.push({
          ...message,
          content_blocks: visible,
        });
      if (protectedMessage) reset();
    }

    if (boundaryAfter.has(id)) {
      entries.push({ kind: "boundary", key: `boundary:${id}`, messageId: id });
      reset();
    }
  }
  return entries;
}
