import ReactDOM from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/fira-code";
import App from "./App";
import { ClientProvider } from "./state/ClientProvider";
import { PreferencesProvider } from "./preferences";
import { TooltipLayer } from "./TooltipLayer";
import "@xyflow/react/dist/style.css";
import "dockview-react/dist/styles/dockview.css";
import "./styles.css";
import { installClientDiagnostics } from "./bridge/diagnostics";
const stopDiagnostics = installClientDiagnostics();
if (import.meta.hot) import.meta.hot.dispose(stopDiagnostics);
ReactDOM.createRoot(document.getElementById("root")!).render(
  <PreferencesProvider>
    <ClientProvider>
      <App />
    </ClientProvider>
    <TooltipLayer />
  </PreferencesProvider>,
);
