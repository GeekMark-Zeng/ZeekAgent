import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { Glyph } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
import { usePanelVisible } from "../docking/panel-visibility";
import { ArtifactPreview } from "../conversation/ArtifactPreview";
import type { BrowserState } from "../../../desktop/browser/contract";
import "./browser-panel.css";

export function BrowserPanel({ sessionId }: { sessionId: string }) {
  const t = useTranslation();
  const visible = usePanelVisible();
  const surface = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<BrowserState>({
    available: false,
    error: "",
    executions: [],
  });
  const [selected, select] = useState("");
  const [background, setBackground] = useState(false);
  const [error, setError] = useState("");
  const [scroll, setScroll] = useState({ x: 0, y: 0 });
  const executions = state.executions.filter(
    (execution) => execution.session_id === sessionId,
  );
  const execution =
    executions.find((item) => item.id === selected) || executions[0];
  const screenshot = state.screenshots?.find(
    (item) => item.session_id === sessionId,
  );
  useEffect(() => {
    const browser = window.zeekDesktop?.browser;
    if (!browser) return;
    let alive = true;
    void browser
      .state()
      .then((value) => {
        if (alive) setState(value);
      })
      .catch((error) => setError(error.message));
    const unsubscribe = browser.onChanged(setState);
    return () => {
      alive = false;
      unsubscribe();
    };
  }, []);
  useEffect(() => {
    const browser = window.zeekDesktop?.browser;
    const element = surface.current;
    if (!browser || !element || !sessionId) return;
    let frame = 0;
    let previous = "";
    let dragging = false;
    const update = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const obstructed = !!document.querySelector(
          '[aria-modal="true"], [role="dialog"], .menu-surface, .toast-region .toast',
        );
        const rect = element.getBoundingClientRect();
        const show =
          visible &&
          !dragging &&
          !background &&
          !obstructed &&
          execution &&
          element.clientWidth > 0 &&
          element.clientHeight > 0;
        const request = {
          sessionId,
          executionId: show ? execution.id : null,
          offset: scroll,
          ...(show
            ? {
                rectangle: {
                  x: Math.max(0, Math.ceil(rect.x)),
                  y: Math.max(0, Math.ceil(rect.y)),
                  width: Math.min(
                    element.clientWidth,
                    window.innerWidth - Math.ceil(rect.x),
                  ),
                  height: Math.min(
                    element.clientHeight,
                    window.innerHeight - Math.ceil(rect.y),
                  ),
                },
              }
            : {}),
        };
        const identity = JSON.stringify(request);
        if (previous === identity) return;
        previous = identity;
        void browser.display(request).catch((error) => setError(error.message));
      });
    };
    const observer = new ResizeObserver(update);
    observer.observe(element);
    const mutations = new MutationObserver(update);
    mutations.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["aria-modal", "class"],
    });
    window.addEventListener("resize", update);
    const dragStart = (event: PointerEvent) => {
      if (
        event.target instanceof Element &&
        event.target.closest(".dv-tab, .dv-floating-titlebar, .dv-sash, .sash")
      ) {
        dragging = true;
        update();
      }
    };
    const dragEnd = () => {
      dragging = false;
      update();
    };
    window.addEventListener("pointerdown", dragStart, true);
    window.addEventListener("pointerup", dragEnd);
    window.addEventListener("pointercancel", dragEnd);
    window.addEventListener("blur", dragEnd);
    update();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      mutations.disconnect();
      window.removeEventListener("resize", update);
      window.removeEventListener("pointerdown", dragStart, true);
      window.removeEventListener("pointerup", dragEnd);
      window.removeEventListener("pointercancel", dragEnd);
      window.removeEventListener("blur", dragEnd);
      void browser.display({ sessionId, executionId: null }).catch(() => {});
    };
  }, [
    sessionId,
    execution?.id,
    execution?.viewport.width,
    execution?.viewport.height,
    visible,
    background,
    scroll,
  ]);
  return (
    <section className="browser-panel">
      <header className="browser-panel-controls">
        <div>
          <strong>{t("Browser preview")}</strong>
          <small>{t("Chromium · isolated page")}</small>
          {execution?.entry_path && (
            <small title={execution.entry_path}>{execution.entry_path}</small>
          )}
        </div>
        {!!execution && (
          <div className="browser-panel-actions">
            <button
              className="button secondary"
              onClick={() => setBackground((value) => !value)}
            >
              {t(background ? "Show preview" : "Run in background")}
            </button>
            {!background && visible && (
              <button
                className="button secondary"
                disabled={execution.control === "requested"}
                onClick={() =>
                  void window.zeekDesktop?.browser
                    ?.inspect(
                      {
                        sessionId,
                        executionId: execution.id,
                      },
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
          </div>
        )}
      </header>
      {executions.length > 1 && (
        <MenuSelect
          label={t("Browser execution")}
          icon="files"
          value={execution?.id || ""}
          options={executions.map((item) => ({
            value: item.id,
            label:
              item.entry_path ||
              (item.step.startsWith("browser_")
                ? t("Browser verification")
                : t(item.step || "Running")),
          }))}
          onChange={select}
        />
      )}
      <div className="browser-panel-status" role="status">
        {execution
          ? t(
              execution.step.startsWith("browser_")
                ? "Browser verification"
                : execution.step || "Running",
            )
          : t(
              screenshot
                ? "Last captured screenshot"
                : "No browser verification is running",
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
              <Glyph name="files" size={30} />
              <strong>
                {t(
                  execution
                    ? "Verification continues in the background"
                    : "Preview appears during browser verification",
                )}
              </strong>
              <p>
                {error ||
                  state.error ||
                  t(
                    state.available
                      ? "The same page is used for verification and live preview."
                      : "Connect the paired desktop service to enable Chromium preview.",
                  )}
              </p>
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
