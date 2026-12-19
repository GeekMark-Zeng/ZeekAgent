import { BaseWindow, WebContentsView, type WebContents } from "electron";

export type StudioWindow = BaseWindow & {
  readonly studioContents: WebContents;
  readonly studioView: WebContentsView;
};
export function createStudioWindow(
  preload: string,
  icon: string,
  development = false,
): StudioWindow {
  const window = new BaseWindow({
    title: "ZeekAgent Studio",
    width: 1440,
    height: 1025,
    minWidth: 560,
    minHeight: 601,
    useContentSize: true,
    frame: false,
    hasShadow: true,
    show: false,
    backgroundColor: "#161d21",
    icon,
  });
  const view = new WebContentsView({
    webPreferences: {
      preload,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      nodeIntegrationInSubFrames: false,
      webviewTag: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      spellcheck: false,
      devTools: development,
    },
  });
  const contents = view.webContents;
  if (development)
    contents.on("before-input-event", (event, input) => {
      if (
        input.type === "keyDown" &&
        input.control &&
        input.shift &&
        input.key.toLowerCase() === "i"
      ) {
        event.preventDefault();
        contents.toggleDevTools();
      }
    });
  window.contentView.addChildView(view);
  const fitContent = () => {
    // Keep the native top border outside the unchanged web viewport. A composed
    // view avoids BrowserWindow's automatic full-window layout overriding this.
    const [width, height] = window.getContentSize();
    const top = window.isMaximized() || window.isFullScreen() ? 0 : 1;
    view.setBounds({ x: 0, y: top, width, height: height - top });
  };
  window.on("resize", fitContent);
  window.on("maximize", fitContent);
  window.on("unmaximize", fitContent);
  window.on("closed", () => {
    if (!contents.isDestroyed()) contents.close();
  });
  fitContent();
  return Object.assign(window, { studioContents: contents, studioView: view });
}

export async function closeStudioContents(window: StudioWindow) {
  const contents = window.studioContents;
  if (contents.isDestroyed()) return;
  await new Promise<void>((resolve) => {
    contents.once("destroyed", resolve);
    contents.close({ waitForBeforeUnload: false });
  });
}
