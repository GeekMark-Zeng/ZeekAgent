import { useEffect, useRef, useState } from "react";
import type { DockviewApi } from "dockview-react";
import type { BrowserState } from "../../../desktop/browser/contract";
import { addPanel, showPanel } from "../docking/layout";
import {
  isAgentBrowserTabId,
  type AgentBrowserTabId,
} from "./agent-browser-id";
export function useAgentBrowserTabs(
  api: DockviewApi | null,
  sessionId: string,
  translate: (value: string) => string,
) {
  const [state, setState] = useState<BrowserState>({
    available: false,
    error: "",
    executions: [],
  });
  const seen = useRef(new Set<string>());
  const translator = useRef(translate);
  translator.current = translate;
  useEffect(() => {
    const browser = window.zeekDesktop?.browser;
    if (!browser || !sessionId) return;
    let alive = true;
    let received = false;
    const release = browser.onChanged((value) => {
      received = true;
      if (alive) setState(value);
    });
    void browser
      .state()
      .then((value) => {
        if (alive && !received) setState(value);
      })
      .catch(() => {});
    return () => {
      alive = false;
      release();
    };
  }, [sessionId]);
  useEffect(() => {
    if (!api) return;
    seen.current.clear();
    return () => {
      for (const panel of [...api.panels])
        if (isAgentBrowserTabId(panel.id)) panel.api.close();
    };
  }, [api, sessionId]);
  useEffect(() => {
    if (!api || !sessionId) return;
    const owned = state.executions.filter(
      (item) => item.session_id === sessionId,
    );
    const active = new Set(owned.map((item) => `agent-browser:${item.id}`));
    for (const execution of owned) {
      if (seen.current.has(execution.id)) continue;
      seen.current.add(execution.id);
      // Retain the last completed page until another scenario opens. Concurrent
      // executions retain distinct tabs; closing a tab never cancels execution.
      for (const panel of [...api.panels])
        if (isAgentBrowserTabId(panel.id) && !active.has(panel.id))
          panel.api.close();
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
      showPanel(api, id, translator.current);
    }
  }, [api, sessionId, state]);
  return () => {
    const execution = state.executions.find(
      (item) => item.session_id === sessionId,
    );
    if (api && execution)
      showPanel(api, `agent-browser:${execution.id}`, translator.current);
    else if (api) showPanel(api, "browser", translator.current);
  };
}
