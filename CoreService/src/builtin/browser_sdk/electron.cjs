// Bind the public SDK transport to one owned Electron page, never the application's browser endpoint.
const { bindDialogs } = require("./electron-dialogs.cjs");
exports.connect = async function connect({
  chromium,
  contents,
  onStage = () => {},
}) {
  onStage("Opening browser page");
  await contents.loadURL("about:blank");
  onStage("Attaching browser control");
  contents.debugger.attach("1.3");
  await contents.debugger.sendCommand("Emulation.setFocusEmulationEnabled", {
    enabled: true,
  });
  let attached = false;
  const { targetInfo: ownedTarget } = await contents.debugger.sendCommand(
    "Target.getTargetInfo",
  );
  const children = new Set();
  const dialogs = bindDialogs(contents);
  const transport = {
    async send(message) {
      try {
        let result;
        if (!message.sessionId && message.method === "Target.setAutoAttach") {
          if (!attached && message.params?.autoAttach) {
            attached = true;
            const { targetInfo } = await contents.debugger.sendCommand(
              "Target.getTargetInfo",
            );
            transport.onmessage?.({
              method: "Target.attachedToTarget",
              params: {
                sessionId: "owned-page",
                targetInfo,
                waitingForDebugger: false,
              },
            });
          }
          result = {};
        } else {
          if (
            message.sessionId &&
            message.sessionId !== "owned-page" &&
            !children.has(message.sessionId)
          )
            throw new Error(
              "CDP session does not belong to this browser execution.",
            );
          if (
            message.method.startsWith("Browser.") &&
            message.method !== "Browser.getVersion"
          )
            throw new Error(
              "Application-wide browser control is not admitted.",
            );
          if (
            message.method.startsWith("Target.") &&
            ![
              "Target.getTargetInfo",
              "Target.setAutoAttach",
              "Target.setDiscoverTargets",
            ].includes(message.method)
          )
            throw new Error("Cross-page target control is not admitted.");
          if (
            message.method === "Target.getTargetInfo" &&
            message.params?.targetId &&
            message.params.targetId !== ownedTarget.targetId
          )
            throw new Error(
              "The requested target does not belong to this execution.",
            );
          result = await contents.debugger.sendCommand(
            message.method,
            message.method === "Emulation.setDeviceMetricsOverride"
              ? {
                  ...message.params,
                  deviceScaleFactor: message.params.deviceScaleFactor || 1,
                }
              : message.params,
            message.sessionId === "owned-page" ? undefined : message.sessionId,
          );
          if (message.method === "Page.handleJavaScriptDialog")
            dialogs.answer(message.params);
        }
        transport.onmessage?.({
          id: message.id,
          sessionId: message.sessionId,
          result,
        });
      } catch (error) {
        transport.onmessage?.({
          id: message.id,
          sessionId: message.sessionId,
          error: { code: -32000, message: error.message },
        });
      }
    },
    close() {
      dialogs.cancel();
      if (!contents.isDestroyed() && contents.debugger.isAttached())
        contents.debugger.detach();
      dialogs.dispose();
    },
  };
  const message = (_event, method, params, sessionId) => {
    if (method === "Target.attachedToTarget") children.add(params.sessionId);
    if (method === "Target.detachedFromTarget")
      children.delete(params.sessionId);
    transport.onmessage?.({
      method,
      params,
      sessionId: sessionId || "owned-page",
    });
  };
  const detach = (_event, reason) => transport.onclose?.(reason);
  contents.debugger.on("message", message);
  contents.debugger.on("detach", detach);
  try {
    onStage("Connecting browser controller");
    const browser = await chromium.connectOverCDP(transport, {
      noDefaults: true,
      timeout: 15000,
    });
    const page = browser.contexts()[0]?.pages()[0];
    if (!page) throw new Error("The owned Chromium page is unavailable.");
    onStage("Browser ready");
    return {
      browser,
      page,
      close: async () => {
        dialogs.cancel();
        try {
          await browser.close();
        } finally {
          dialogs.dispose();
          contents.debugger.removeListener("message", message);
          contents.debugger.removeListener("detach", detach);
        }
      },
    };
  } catch (error) {
    transport.close();
    throw error;
  }
};
