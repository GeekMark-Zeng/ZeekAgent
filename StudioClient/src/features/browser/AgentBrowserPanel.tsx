import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { Glyph, IconButton } from "../../ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { ArtifactPreview } from "../conversation/ArtifactPreview";
import type { BrowserState } from "../../../desktop/browser/contract";
import type { BrowserRectangle } from "../../../desktop/browser/tab-contract";
import { useBrowserSurface } from "./use-browser-surface";
import "./browser-panel.css";

export function AgentBrowserPanel({
  sessionId,
  executionId,
  onTitle,
  onNewTab,
}: {
  sessionId: string;
  executionId: string;
  onTitle(title: string, url: string): void;
  onNewTab(): void;
}) {
  const t = useTranslation();
  const visible = usePanelVisible();
  const surface = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<BrowserState>({
    available: false,
    error: "",
    executions: [],
  });
  const [background, setBackground] = useState(false);
  const [error, setError] = useState("");
  const [scroll, setScroll] = useState({ x: 0, y: 0 });
  const execution = state.executions.find(
    (item) => item.id === executionId && item.session_id === sessionId,
  );
  const lastAddress = useRef("");
  if (execution)
    lastAddress.current = execution.url || execution.entry_path || "";
  const screenshot = state.screenshots?.find(
    (item) =>
      item.session_id === sessionId && item.execution_id === executionId,
  );
  useEffect(() => {
    const browser = window.zeekDesktop?.browser;
    if (!browser) return;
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
      .catch((error) => {
        if (alive) setError(error.message);
      });
    return () => {
      alive = false;
      release();
    };
  }, []);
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
    (rectangle?: BrowserRectangle) => {
      if (!sessionId) return;
      void window.zeekDesktop?.browser
        ?.display({
          sessionId,
          executionId,
          rectangle,
          offset: scroll,
        })
        .catch((error) => setError(error.message));
    },
    [sessionId, executionId, scroll],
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
                disabled={execution.control === "requested"}
                onClick={() =>
                  void window.zeekDesktop?.browser
                    ?.inspect(
                      { sessionId, executionId },
                      execution.control === "manual",
                    )
                    .catch((error) => setError(error.message))
                }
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
        <IconButton icon="plus" label="New tab" onClick={onNewTab} />
      </div>
      <div className="browser-panel-status" role="status">
        {t(
          execution
            ? "Browser verification"
            : screenshot
              ? "Last captured screenshot"
              : "Verification finished",
        )}
      </div>
      <div
        className="browser-panel-surface"
        ref={surface}
        onScroll={(event) =>
          setScroll({
            x: Math.round(event.currentTarget.scrollLeft),
            y: Math.round(event.currentTarget.scrollTop),
          })
        }
      >
        {execution && !background && (
          <div
            aria-hidden="true"
            style={{
              width: execution.viewport.width,
              height: execution.viewport.height,
            }}
          />
        )}
        {!execution && screenshot ? (
          <ArtifactPreview id={screenshot.artifact_id} image />
        ) : (
          (!execution || background) && (
            <div className="browser-panel-empty">
              <Glyph name="globe" size={30} />
              <strong>
                {t(
                  execution
                    ? "Verification continues in the background"
                    : "Verification finished",
                )}
              </strong>
              {!!(error || state.error) && <p>{error || state.error}</p>}
            </div>
          )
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
