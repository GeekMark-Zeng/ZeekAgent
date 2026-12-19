import { useEffect, useRef } from "react";
import type { DockviewApi } from "dockview-react";
import { useVerificationBrowserState } from "./use-verification-browser-state";
import { addPanel, showPanel } from "../docking/layout";
import {
  isAgentBrowserTabId,
  type AgentBrowserTabId,
} from "../../../../../packages/client-core/browser/agent-browser-id";
export function useAgentBrowserTabs(
  api: DockviewApi | null,
  sessionId: string,
  translate: (value: string) => string,
  requestedPanel?: string,
) {
  const state = useVerificationBrowserState(sessionId);
  const seen = useRef(new Set<string>());
  const lastShot = useRef<string | null>(null);
  const followingShot = useRef("");
  const translator = useRef(translate);
  translator.current = translate;
  useEffect(() => {
    if (!api) return;
    seen.current.clear();
    lastShot.current = null;
    followingShot.current = "";
    return () => {
      for (const panel of [...api.panels])
        if (isAgentBrowserTabId(panel.id)) panel.api.close();
    };
  }, [api, sessionId]);
  useEffect(() => {
    if (!api || !sessionId || !state) return;
    const owned = state.executions.filter(
      (item) => item.session_id === sessionId,
    );
    const active = new Set(owned.map((item) => `agent-browser:${item.id}`));
    const viewingSource = (isAgentBrowserTabId(requestedPanel) || requestedPanel === "verification") &&
      api.activePanel?.id === requestedPanel;
    for (const execution of owned) {
      if (seen.current.has(execution.id)) continue;
      seen.current.add(execution.id);
      const id: AgentBrowserTabId = `agent-browser:${execution.id}`;
      const panel = addPanel(api, id, translator.current);
      panel.api.setTitle(
        execution.title ||
          execution.entry_path?.split("/").pop() ||
          translator.current("Browser"),
      );
      panel.api.updateParameters({
        browserUrl: execution.url || execution.entry_path || "",
      });
      if (!viewingSource) showPanel(api, id, translator.current);
    }
    const shot = state.screenshots
      ?.filter((item) => item.session_id === sessionId)
      .at(-1);
    const artifact = shot?.artifact_id || "";
    if (
      !viewingSource && artifact &&
      lastShot.current !== null &&
      artifact !== lastShot.current
    ) {
      showPanel(api, "verification", translator.current);
      followingShot.current = shot?.execution_id || "";
    } else if (!viewingSource && followingShot.current) {
      const next = owned.find((item) => item.id === followingShot.current);
      if (
        next?.step.startsWith("browser_") &&
        next.step !== "browser_screenshot"
      ) {
        if (
          api.activePanel?.id === "verification" &&
          api.getPanel(`agent-browser:${next.id}`)
        )
          showPanel(api, `agent-browser:${next.id}`, translator.current);
        followingShot.current = "";
      }
    }
    lastShot.current = artifact;
    for (const panel of [...api.panels]) {
      if (!isAgentBrowserTabId(panel.id) || active.has(panel.id) ||
        (viewingSource && panel.id === requestedPanel)) continue;
      if (
        panel.api.isActive &&
        shot?.execution_id &&
        panel.id === `agent-browser:${shot.execution_id}`
      )
        showPanel(api, "verification", translator.current);
      panel.api.close();
    }
  }, [api, sessionId, state, requestedPanel]);
  return () => {
    const execution = state?.executions.find(
      (item) => item.session_id === sessionId,
    );
    if (api && execution)
      showPanel(api, `agent-browser:${execution.id}`, translator.current);
    else if (api) showPanel(api, "browser", translator.current);
  };
}
