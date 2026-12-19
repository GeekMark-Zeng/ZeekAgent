import { useEffect, useMemo, useState } from "react";
import { desktopWindow } from "../../../packages/desktop-bridge/channel-client";
import { Localized } from "../../../packages/design-system/i18n";
import { Glyph } from "../../../packages/design-system/ui";

export function WindowControls({
  onError,
}: {
  onError: (message: string) => void;
}) {
  const nativeWindow = useMemo(
    () => desktopWindow(),
    [],
  );
  const [maximized, setMaximized] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!nativeWindow) return;
    let active = true;
    let revision = 0;
    let unlisten: (() => void) | undefined;
    const refresh = () => {
      const current = ++revision;
      void nativeWindow
        .isMaximized()
        .then((value) => {
          if (active && current === revision) setMaximized(value);
        })
        .catch((error) => {
          if (active) onError(String(error));
        });
    };
    void nativeWindow
      .onResized(refresh)
      .then((stop) => {
        if (active) {
          unlisten = stop;
          refresh();
        } else stop();
      })
      .catch((error) => {
        if (active) onError(String(error));
      });
    return () => {
      active = false;
      unlisten?.();
    };
  }, [nativeWindow, onError]);

  if (!nativeWindow) return null;
  const perform = async (action: "minimize" | "toggleMaximize" | "close") => {
    if (busy) return;
    setBusy(true);
    try {
      await nativeWindow[action]();
      if (action === "toggleMaximize")
        setMaximized(await nativeWindow.isMaximized());
    } catch (error) {
      onError(String(error));
    } finally {
      setBusy(false);
    }
  };
  const maximizeLabel = maximized ? "Restore window" : "Maximize window";
  return (
    <Localized>
      <div
        className="window-controls"
        role="group"
        aria-label="Window controls"
        data-desktop-drag-region="false"
      >
        <button
          type="button"
          className="window-control"
          aria-label="Minimize window"
          data-tooltip="Minimize window"
          aria-describedby="zeek-tooltip"
          disabled={busy}
          onClick={() => void perform("minimize")}
        >
          <Glyph name="minus" size={15} />
        </button>
        <button
          type="button"
          className="window-control"
          aria-label={maximizeLabel}
          data-tooltip={maximizeLabel}
          aria-describedby="zeek-tooltip"
          disabled={busy}
          onClick={() => void perform("toggleMaximize")}
        >
          <Glyph name={maximized ? "copy" : "stop"} size={14} />
        </button>
        <button
          type="button"
          className="window-control window-close"
          aria-label="Close window"
          data-tooltip="Close window"
          aria-describedby="zeek-tooltip"
          disabled={busy}
          onClick={() => void perform("close")}
        >
          <Glyph name="close" size={17} />
        </button>
      </div>
    </Localized>
  );
}
