export type AgentBrowserTabId = `agent-browser:${string}`;
export function isAgentBrowserTabId(id: unknown): id is AgentBrowserTabId {
  return typeof id === "string" && /^agent-browser:[a-f0-9]{48}$/.test(id);
}
