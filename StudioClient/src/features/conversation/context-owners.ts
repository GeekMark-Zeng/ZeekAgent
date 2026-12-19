import { text, type RecordValue } from "../../../packages/client-core/records";

export function mainContextInvocation(invocations: RecordValue[]): string {
  return text(
    invocations
      .filter((item) => item.kind === "main_agent" && !item.parent_id)
      .sort((left, right) =>
        text(left.created_at).localeCompare(text(right.created_at)),
      )
      .at(-1)?.id,
  );
}

export function contextAgentName(invocation: RecordValue): string {
  if (text(invocation.title)) return text(invocation.title);
  const reference = text(invocation.agent_ref, "Agent");
  return reference === "builtin:zeekagent"
    ? "ZeekAgent"
    : reference.replace(/^builtin:/, "");
}

export function childContextInvocations(
  invocations: RecordValue[],
): RecordValue[] {
  return invocations
    .filter((item) => item.parent_id || item.kind === "subagent")
    .sort(
      (left, right) =>
        text(left.created_at).localeCompare(text(right.created_at)) ||
        text(left.id).localeCompare(text(right.id)),
    );
}
