import { createRoot } from "react-dom/client";
import { useEffect, useState } from "react";
import { PreferencesProvider } from "../../src/preferences";
import { Glyph, IconButton } from "../../src/ui";
import { MarkdownMessage } from "../../src/MarkdownMessage";
import { RunningSpinner } from "../../src/features/conversation/RunningSpinner";
import { ConversationLoading } from "../../src/features/conversation/ConversationLoading";
import { activityAppearance } from "../../src/features/hyperagent/work-item-activity";
import { ToastRegion } from "../../src/features/notifications/ToastRegion";
import { useNotifications } from "../../src/features/notifications/use-notifications";
import "../../src/styles.css";
import "../../src/features/conversation/conversation-search.css";
import "../../src/features/browser/browser-panel.css";
import "../../src/features/changes/changes-panel.css";
import "../../src/features/hyperagent/directory.css";
import "../../src/features/hyperagent/coordination-console.css";

function StatusMotion() {
  const [busy, setBusy] = useState(true);
  const { notice, notifications, dismiss } = useNotifications();
  useEffect(() => {
    if (busy) notice("Loading");
  }, [busy, notice]);
  const task = activityAppearance(busy ? "running" : "execution_finished");
  return (
    <main style={{ display: "grid", gap: 16, padding: 20 }}>
      <button className="button" style={{ width: 128 }} onClick={() => setBusy(!busy)}>
        {busy ? "Finish" : "Start"}
      </button>
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 44 }}>
        <span className="session-open" style={{ width: "auto", padding: 0 }}>
          Session
          {busy && <RunningSpinner label="Running" className="session-running" />}
        </span>
        <span>Agent</span>
        {busy && <RunningSpinner label="Agent" className="agent-menu-spinner" />}
        <span>HyperAgent</span>
        {busy && <RunningSpinner label="Directory" className="hyper-running" />}
        <span>Task</span>
        <Glyph name={task.icon} className={task.busy ? "hyper-spinning" : undefined} />
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
        <span>Search</span>
        {busy && <span className="conversation-search-loading" />}
        <span>Changes</span>
        <IconButton icon="refresh" label="Refresh" className={busy ? "change-refresh-loading" : ""} disabled={busy} />
      </div>
      <div>Browser</div>
      {busy && <div className="browser-loading-line" role="progressbar" aria-label="Loading page" />}
      <MarkdownMessage text="Response" streaming={busy} />
      {busy && <ConversationLoading />}
      <ToastRegion notifications={notifications} dismiss={dismiss} />
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<PreferencesProvider><StatusMotion /></PreferencesProvider>);
