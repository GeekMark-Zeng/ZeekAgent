import { record, records, text, type RecordValue } from "../../state/records";

export function planMessageAnchor(messages: RecordValue[], phase: RecordValue) {
  const boundary = Date.parse(text(record(phase.details).completed_at));
  if (Number.isFinite(boundary)) {
    return messages
      .filter((message) => Date.parse(text(message.created_at)) <= boundary)
      .at(-1);
  }
  // Legacy runs predate durable phase times. Locate the initial saved-plan group,
  // stopping before implementation writes so subsequent plan edits do not move it.
  const calls = new Set<string>();
  let last = -1;
  outer: for (const [index, message] of messages.entries()) {
    for (const block of records(message.content_blocks)) {
      if (
        block.type === "tool_call" &&
        ["write_file", "edit_file"].includes(text(block.tool_name))
      ) {
        const path = text(record(block.data).path)
          .replaceAll("\\", "/")
          .replace(/^\.\//, "");
        if (path.startsWith(".plan/")) {
          last = index;
          if (block.tool_call_id) calls.add(text(block.tool_call_id));
        } else if (last >= 0 && path) break outer;
      }
      if (block.type === "tool_result" && calls.has(text(block.tool_call_id)))
        last = index;
    }
  }
  if (last < 0) return messages.at(-1);
  const next = messages[last + 1];
  const blocks = records(next?.content_blocks);
  if (
    next?.role === "assistant" &&
    next.status !== "streaming" &&
    blocks.some((block) => block.type === "text") &&
    blocks.every((block) => ["text", "reasoning"].includes(text(block.type)))
  )
    return next;
  return messages[last];
}
