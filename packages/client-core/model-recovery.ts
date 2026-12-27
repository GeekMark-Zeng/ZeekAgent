// Only trusted, fixed run reasons can be translated as recovery instructions.
const reasons = new Set([
  "Reconcile the model request before continuing.",
  "The provider returned an HTTP error. Check the model request before continuing.",
  "The connection was interrupted. Check the model request before continuing.",
  "The model request timed out. Check its outcome before continuing.",
  "The model response was invalid or incomplete. Check the request before continuing.",
  "The model response exceeded the transfer limit. Check the request before continuing.",
  "The model request was interrupted. Check its outcome before continuing.",
]);

export function modelRecoveryMessage(value: unknown, inWorkspace = false) {
  if (typeof value !== "string" || !reasons.has(value)) return "";
  if (value !== "Reconcile the model request before continuing.") return value;
  return inWorkspace
    ? "The model request is unconfirmed. Check the recorded operation before continuing."
    : "The model request is unconfirmed. Check the workspace conversation before sending it again.";
}
