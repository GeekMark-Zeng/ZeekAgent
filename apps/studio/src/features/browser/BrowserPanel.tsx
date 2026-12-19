import { useCallback, useEffect, useRef, useState } from "react";
import type {
  BrowserRectangle,
  BrowserTabId,
  BrowserTabRequest,
  BrowserTabState,
} from "../../../../../contracts/ipc/tab-contract";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { useBrowserSurface } from "./use-browser-surface";
import "./browser-panel.css";

export function BrowserPanel({
  tabId,
  onNewTab,
  onTitle,
}: {
  tabId: BrowserTabId;
  onNewTab(): void;
  onTitle(title: string, url: string): void;
}) {
  const t = useTranslation();
  const visible = usePanelVisible();
  const surface = useRef<HTMLDivElement>(null);
  const [tab, setTab] = useState<BrowserTabState>();
  const [tabCount, setTabCount] = useState(0);
  const [address, setAddress] = useState("");
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");
  const browsing = window.zeekDesktop?.browsing;
  useEffect(() => {
    if (!browsing) return;
    let alive = true;
    const update = (state: { tabs: BrowserTabState[] }) => {
      if (alive) {
        setTab(state.tabs.find((item) => item.id === tabId));
        setTabCount(state.tabs.length);
      }
    };
    const release = browsing.onChanged(update);
    void browsing
      .request({ action: "create", id: tabId })
      .then(update)
      .catch((error) => {
        if (alive) setError(error.message);
      });
    return () => {
      alive = false;
      release();
    };
  }, [browsing, tabId]);
  const blank = !tab?.url || tab.url === "about:blank";
  useEffect(() => {
    if (!editing) setAddress(blank ? "" : tab!.url);
  }, [tab?.url, blank, editing]);
  useEffect(() => {
    onTitle(
      blank ? t("New browser tab") : tab?.title || tab?.url || t("Browser"),
      blank ? "" : tab!.url,
    );
  }, [blank, tab?.title, tab?.url, onTitle, t]);
  const display = useCallback(
    (rectangle?: BrowserRectangle) => {
      void browsing
        ?.request({ action: "display", id: tabId, rectangle })
        .catch((error) => setError(error.message));
    },
    [browsing, tabId],
  );
  useBrowserSurface(surface, visible && !blank, display);
  const perform = (request: BrowserTabRequest) => {
    setError("");
    void browsing
      ?.request(request)
      .then((state) => {
        setTab(state.tabs.find((item) => item.id === tabId));
      })
      .catch((error) => setError(error.message));
  };
  const loadingError = error || tab?.error;
  return (
    <section
      className="browser-panel user-browser-panel"
      aria-label={t("Browser tab")}
    >
      <form
        className="browser-navigation"
        onSubmit={(event) => {
          event.preventDefault();
          setEditing(false);
          perform({ action: "navigate", id: tabId, url: address });
        }}
      >
        <IconButton
          type="button"
          icon="back"
          label="Back"
          disabled={!tab?.canGoBack}
          onClick={() => perform({ action: "back", id: tabId })}
        />
        <IconButton
          type="button"
          icon="right"
          label="Forward"
          disabled={!tab?.canGoForward}
          onClick={() => perform({ action: "forward", id: tabId })}
        />
        <IconButton
          type="button"
          icon={tab?.loading ? "close" : "refresh"}
          label={tab?.loading ? "Stop loading" : "Reload page"}
          disabled={!tab || blank}
          onClick={() =>
            perform({ action: tab?.loading ? "stop" : "reload", id: tabId })
          }
        />
        <div className="browser-address">
          <Glyph
            name={tab?.url.startsWith("https:") ? "shield" : "globe"}
            size={15}
          />
          <input
            aria-label={t("Browser address")}
            placeholder={t("Enter a website address")}
            value={address}
            spellCheck={false}
            autoCapitalize="off"
            inputMode="url"
            disabled={!browsing}
            onFocus={() => setEditing(true)}
            onBlur={() => setEditing(false)}
            onChange={(event) => setAddress(event.target.value)}
          />
        </div>
        <IconButton
          type="button"
          icon="plus"
          label="New browser tab"
          disabled={tabCount >= 32}
          onClick={onNewTab}
        />
      </form>
      {tab?.loading && (
        <div
          className="browser-loading-line"
          role="progressbar"
          aria-label={t("Loading page")}
        />
      )}
      <div className="browser-page-surface" ref={surface}>
        {blank && (
          <div className="browser-panel-empty">
            <Glyph name="globe" size={42} />
            <strong>{t("New browser tab")}</strong>
            <p>
              {t(
                browsing
                  ? "Enter an address to browse the web."
                  : "Desktop browser is unavailable.",
              )}
            </p>
          </div>
        )}
      </div>
      {!!loadingError && (
        <p className="browser-navigation-error" role="alert">
          {loadingError}
        </p>
      )}
    </section>
  );
}
