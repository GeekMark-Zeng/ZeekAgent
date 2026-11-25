export type ConversationLocation = { objective: string; workspaceSession: string };

export function chatKey(scope: string, epoch: string, conversation?: string) {
  return JSON.stringify(["zeek-hyper-conversations", scope, epoch, conversation ?? null]);
}

export function readLocation(key: string): ConversationLocation | undefined {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved && typeof saved.objective === "string" && typeof saved.workspaceSession === "string")
      return { objective: saved.objective, workspaceSession: saved.workspaceSession };
  } catch { /* Navigation works in this window when storage is unavailable. */ }
  return undefined;
}

export function rememberLocation(key: string, objective: string, workspaceSession = "") {
  try { localStorage.setItem(key, JSON.stringify({ objective, workspaceSession })); }
  catch { /* A cached navigation position is optional. */ }
}
