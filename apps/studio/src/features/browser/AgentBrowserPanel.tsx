import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { useVerificationBrowserState } from "./use-verification-browser-state";
import type { BrowserRectangle } from "../../../../../contracts/ipc/tab-contract";
import { useBrowserSurface } from "./use-browser-surface";
import "./browser-panel.css";

function onStudioResize(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

const readStudioZoom = () => window.zeekDesktop?.browser?.zoomFactor?.() ?? 1;

export function AgentBrowserPanel({
  sessionId,
  executionId,
  expectedOwner,
  onTitle,
  onNewTab,
}: {
  sessionId: string;
  executionId: string;
  expectedOwner?: { runId: string; generation: number };
  onTitle(title: string, url: string): void;
  onNewTab(): void;
}) {
  const t = useTranslation();
  const visible = usePanelVisible();
  const surface = useRef<HTMLDivElement>(null);
  const state = useVerificationBrowserState(sessionId);
  const [background, setBackground] = useState(false);
  const [inspectionError, setInspectionError] = useState("");
  const [placementError, setPlacementError] = useState("");
  const error = inspectionError || placementError;
  const [presented, setPresented] = useState("");
  const placement = useRef(0);
  const zoom = useSyncExternalStore(onStudioResize, readStudioZoom);
  const execution = state?.executions.find(
    (item) => item.id === executionId && item.session_id === sessionId &&
      (!expectedOwner || (item.run_id === expectedOwner.runId && item.generation === expectedOwner.generation)),
  );
  const lastAddress = useRef("");
  if (execution)
    lastAddress.current = execution.url || execution.entry_path || "";
  useEffect(() => {
    if (execution)
      onTitle(
        execution.title ||
          execution.entry_path?.split("/").pop() ||
          t("Browser"),
        execution.url || execution.entry_path || "",
      );
  }, [execution?.title, execution?.url, execution?.entry_path, onTitle, t]);
  const display = useCallback(
    (rectangle?: BrowserRectangle, offset?: { x: number; y: number }) => {
      const revision = ++placement.current;
      if (!rectangle) setPresented("");
      const browser = window.zeekDesktop?.browser;
      if (!sessionId || !browser) return;
      void browser.display({ sessionId, executionId, rectangle, offset }).then(() => {
        if (revision !== placement.current) return;
        setPresented(rectangle ? executionId : "");
        setPlacementError("");
      }, error => {
        if (revision === placement.current) {
          setPresented("");
          setPlacementError(error.message);
        }
      });
    },
    [sessionId, executionId],
  );
  useBrowserSurface(
    surface,
    visible && !background && !!execution,
    display,
    `${execution?.viewport.width}:${execution?.viewport.height}`,
  );
  return (
    <section
      className="browser-panel agent-browser-panel"
      aria-label={t("Browser tab")}
    >
      <div className="browser-navigation">
        <div className="browser-address">
          <Glyph name="shield" size={15} />
          <input
            aria-label={t("Browser address")}
            readOnly
            value={lastAddress.current}
            placeholder={t("Browser verification")}
          />
        </div>
        {!!execution && (
          <>
            <IconButton
              icon="browser"
              label={background ? "Show page" : "Run in background"}
              onClick={() => setBackground((value) => !value)}
            />
            {!background && visible && (
              <button
                className="button secondary"
                disabled={execution.control === "requested" ||
                  (execution.control !== "manual" && presented !== executionId)}
                onClick={() => {
                  setInspectionError("");
                  void window.zeekDesktop?.browser
                    ?.inspect(
                      { sessionId, executionId },
                      execution.control === "manual",
                    )
                    .catch((error) => setInspectionError(error.message));
                }}
              >
                {t(
                  execution.control === "manual"
                    ? "End inspection"
                    : execution.control === "requested"
                      ? "Waiting for step boundary"
                      : "Inspect manually",
                )}
              </button>
            )}
          </>
        )}
        <IconButton icon="plus" label="New browser tab" onClick={onNewTab} />
      </div>
      <div className="browser-panel-status" role="status">
        {t(execution ? "Browser verification" : "Verification finished")}
      </div>
      {error && <p className="browser-panel-error" role="alert">{t(error)}</p>}
      <div className="browser-panel-surface" ref={surface}>
        {execution && !background && (
          <div
            aria-hidden="true"
            style={{
              width: execution.viewport.width / zoom,
              height: execution.viewport.height / zoom,
            }}
          />
        )}
        {(!execution || background) && (
          <div className="browser-panel-empty">
            <Glyph name="globe" size={30} />
            <strong>
              {t(
                execution
                  ? "Verification continues in the background"
                  : "Verification finished",
              )}
            </strong>
            {!!state?.error && !error && <p>{state.error}</p>}
          </div>
        )}
      </div>
      <footer>
        {t(
          execution?.control === "manual"
            ? "Manual inspection · fresh verification will be required"
            : "Viewing only · automatic verification owns the page input",
        )}
        {execution && !background && (
          <span> · {t("Original viewport · scroll to view")}</span>
        )}
      </footer>
    </section>
  );
}
