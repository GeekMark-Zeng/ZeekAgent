import ReactDOM from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/fira-code";
import App from "./App";
import { ClientProvider } from "./state/ClientProvider";
import { PreferencesProvider } from "./preferences";
import { TooltipLayer } from "./TooltipLayer";
import "dockview-react/dist/styles/dockview.css";
import "./styles.css";
import { installClientDiagnostics } from "../../../packages/desktop-bridge/diagnostics";
import { initializeDesktop } from "../../../packages/desktop-bridge/bootstrap";
import "./styles/desktop-window.css";
const stopDiagnostics = installClientDiagnostics();
if (import.meta.hot) import.meta.hot.dispose(stopDiagnostics);
void initializeDesktop()
  .then(() =>
    ReactDOM.createRoot(document.getElementById("root")!).render(
      <PreferencesProvider>
        <ClientProvider>
          <App />
        </ClientProvider>
        <TooltipLayer />
      </PreferencesProvider>,
    ),
  )
  .catch((error) => {
    const root = document.getElementById("root")!;
    root.setAttribute("role", "alert");
    root.textContent =
      error instanceof Error
        ? error.message
        : "Desktop initialization failed. Existing data was preserved.";
  });
