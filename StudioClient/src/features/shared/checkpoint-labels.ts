import { text, type RecordValue } from "../../../packages/client-core/records";

const positions: Record<string, string> = {
  context: "Preparing context",
  intent: "Reviewing the request",
  implementation: "Ready to execute",
  coordination: "Coordinating tasks",
  verification: "Ready for verification",
  repair: "Repairing findings",
  prepare_response: "Preparing the final response",
  response: "Writing the final response",
  conclusion: "Finalizing the response",
  complete: "Execution finished",
  workflow: "Workflow execution",
};

export function checkpointStep(
  item: RecordValue,
  t: (value: string) => string,
) {
  return typeof item.superstep === "number"
    ? t("Step {step}").replace("{step}", String(item.superstep))
    : "";
}

export function checkpointNodes(item: RecordValue) {
  return Array.isArray(item.recorded_nodes)
    ? item.recorded_nodes.filter((v): v is string => typeof v === "string")
    : [];
}

export function checkpointTitle(
  item: RecordValue,
  nodes: string[],
  step: string,
  t: (value: string) => string,
) {
  if (
    item.position === "verification" &&
    typeof item.evidence_round === "number"
  )
    return t("Verification follow-up {round}").replace(
      "{round}",
      String(item.evidence_round),
    );
  if (
    item.position === "workflow" &&
    nodes.length === 1 &&
    item.recorded_node_count === 1
  )
    return t("Saved workflow node: {node}").replace("{node}", nodes[0]);
  const position = text(item.position);
  return Object.hasOwn(positions, position)
    ? t(positions[position])
    : step || t("Saved progress");
}

export function checkpointDateFormat(language: string) {
  return new Intl.DateTimeFormat(language, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
}
