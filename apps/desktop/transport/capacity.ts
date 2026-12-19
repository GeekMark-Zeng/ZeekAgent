import type { ServiceRequest } from "../../../packages/client-sdk/protocol";

// Keep control traffic and long-lived streams out of the ordinary request pool.
export const transportCapacity = {
  normal: { active: 32, queued: 128 },
  control: { active: 8, queued: 16 },
  stream: { active: 16, queued: 0 },
  transfer: { active: 4, queued: 8 },
} as const;
export type TransportLane = keyof typeof transportCapacity;
export const queueTimeoutMs = 15000;

const controlOperations = new Set<ServiceRequest["operation"]>([
  "getHealth",
  "cancelRun",
  "stopSession",
  "stopProcess",
  "cancelAgentTask",
  "cancelMemoryIndexJob",
  "decideApproval",
  "revokeGrant",
  "withdrawHyperFileHandoff",
  "submitRunInput",
  "resumeRun",
  "resumeJob",
  "pauseHyperObjective",
  "stopHyperObjective",
  "resumeHyperObjective",
  "pauseHyperTask",
  "resumeHyperTask",
  "stopHyperTask",
  "detachHyperTask",
  "updateHyperTaskExecutionSettings",
  "updateHyperWorkspacePolicy",
  "updateHyperAgent",
  "submitHyperObjectiveInput",
]);

export function requestLane(
  operation: ServiceRequest["operation"],
): TransportLane {
  return controlOperations.has(operation) ? "control" : "normal";
}
