import { createRef } from "react";
import { createRoot } from "react-dom/client";
import type { DesktopMenus } from "../../../contracts/ipc/menus";
import { PreferencesProvider } from "../../../apps/studio/src/preferences";
import { DockLayout } from "../../../apps/studio/src/features/docking/DockLayout";
import "dockview-react/dist/styles/dockview.css";
import "../../../apps/studio/src/styles.css";

const menus: DesktopMenus = {
  configure: async ({ popupId, size }) => ({
    popupId,
    url: new URL("menu.html", location.href).href,
    frameName: popupId,
    width: size.width,
    height: size.height,
  }),
  onClosed: () => () => {},
  show: async (id) => {
    document.body.dataset.open = id;
  },
  close: async (id) => {
    document.body.dataset.closed = id;
  },
};
Object.defineProperty(window, "zeekDesktop", { value: { menus } });
window.addEventListener("error", (event) => {
  if (event.message.startsWith("ResizeObserver loop")) {
    const body = document.body;
    body.dataset.resizeErrors = String(Number(body.dataset.resizeErrors ?? 0) + 1);
  }
});
createRoot(document.getElementById("root")!).render(
  <PreferencesProvider>
    <div className="conversation-layout">
      <DockLayout
        controller={createRef()}
        toolbar={null}
        panels={{
          conversation: "Chat",
          changes: "Review changes",
          browser: "Open browser",
          context: "Context",
          trace: "Trace",
          checkpoints: "Restore a checkpoint",
        }}
      />
    </div>
  </PreferencesProvider>,
);
