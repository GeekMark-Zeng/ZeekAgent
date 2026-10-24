// Adapt the SDK's public CDP transport to one owned, native WebView2 page.
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const { join } = require("node:path");

const events = [
  "Target.attachedToTarget",
  "Target.detachedFromTarget",
  "Target.targetInfoChanged",
  "Runtime.executionContextCreated",
  "Runtime.executionContextDestroyed",
  "Runtime.executionContextsCleared",
  "Runtime.bindingCalled",
  "Runtime.consoleAPICalled",
  "Runtime.exceptionThrown",
  "Log.entryAdded",
  "Page.frameAttached",
  "Page.frameDetached",
  "Page.frameNavigated",
  "Page.frameRequestedNavigation",
  "Page.javascriptDialogOpening",
  "Page.javascriptDialogClosed",
  "Page.navigatedWithinDocument",
  "Page.lifecycleEvent",
  "Page.loadEventFired",
  "Page.domContentEventFired",
  "Page.fileChooserOpened",
  "Page.screencastFrame",
  "Page.windowOpen",
  "Inspector.targetCrashed",
  "Fetch.requestPaused",
  "Fetch.authRequired",
  "Network.requestWillBeSent",
  "Network.requestWillBeSentExtraInfo",
  "Network.requestServedFromCache",
  "Network.responseReceived",
  "Network.responseReceivedExtraInfo",
  "Network.loadingFinished",
  "Network.loadingFailed",
  "Network.webSocketCreated",
  "Network.webSocketClosed",
  "Network.webSocketFrameReceived",
  "Network.webSocketFrameSent",
  "Network.webSocketWillSendHandshakeRequest",
  "Network.webSocketHandshakeResponseReceived",
  "Network.webSocketFrameError",
];

exports.connect = async function connect({
  chromium,
  runtime,
  scratch,
  snapshot,
}) {
  const child = spawn(
    join(__dirname, "host.exe"),
    [runtime, join(scratch, "webview"), snapshot],
    {
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    },
  );
  let nextId = 0,
    closed = false,
    started = false,
    browser;
  const pending = new Map();
  let resolveReady, rejectReady;
  const ready = new Promise((resolve, reject) => {
    resolveReady = resolve;
    rejectReady = reject;
  });
  const transport = {
    send(message) {
      void send(message).catch((error) => {
        transport.onmessage?.({
          id: message.id,
          sessionId: message.sessionId,
          error: { code: -32000, message: error.message },
        });
      });
    },
    close() {
      child.stdin.end();
      finish("Native WebView2 transport closed");
    },
  };
  function finish(reason) {
    if (closed) return;
    closed = true;
    rejectReady(new Error(reason));
    for (const request of pending.values()) request.reject(new Error(reason));
    pending.clear();
    transport.onclose?.(reason);
  }
  function call(method, params = {}, session = "") {
    if (closed) return Promise.reject(new Error("Native WebView2 is closed"));
    return new Promise((resolve, reject) => {
      const id = String(++nextId);
      pending.set(id, { resolve, reject });
      child.stdin.write(
        ["C", id, session, method, JSON.stringify(params)].join("\t") + "\n",
      );
    });
  }
  async function send(message) {
    let result;
    if (!message.sessionId && message.method === "Target.setAutoAttach") {
      if (!started && message.params?.autoAttach) {
        // The native API already owns the top-page session. Only its envelope is adapted;
        // target identity, page state, input and observations all come from native CDP.
        started = true;
        const { targetInfo } = await call("Target.getTargetInfo");
        transport.onmessage?.({
          method: "Target.attachedToTarget",
          params: {
            sessionId: "zeek-main",
            targetInfo,
            waitingForDebugger: false,
          },
        });
      }
      result = {};
    } else {
      result = await call(
        message.method,
        message.params,
        message.sessionId === "zeek-main" ? "" : message.sessionId || "",
      );
    }
    transport.onmessage?.({
      id: message.id,
      sessionId: message.sessionId,
      result,
    });
  }
  child.on("error", (error) => finish(error.message));
  child.on("exit", (code) =>
    finish("Native WebView2 exited with code " + code),
  );
  child.stdin.on("error", (error) => finish(error.message));
  child.stderr.on("data", (data) => process.stderr.write(data));
  createInterface({ input: child.stdout }).on("line", (line) => {
    if (Buffer.byteLength(line) > 32 * 1024 * 1024) {
      finish("Native CDP output exceeds its byte boundary");
      return;
    }
    const fields = line.split("\t");
    try {
      if (fields[0] === "S") {
        for (const name of events) child.stdin.write("E\t" + name + "\n");
        resolveReady();
      } else if (fields[0] === "F")
        finish("Native WebView2 " + fields.slice(1).join(": "));
      else if (fields[0] === "R") {
        const request = pending.get(fields[1]);
        pending.delete(fields[1]);
        const value = JSON.parse(fields[3] || "{}");
        if (fields[2] !== "0")
          request?.reject(
            new Error(
              value.error?.message || "Native CDP HRESULT " + fields[2],
            ),
          );
        else request?.resolve(value);
      } else if (fields[0] === "E") {
        transport.onmessage?.({
          method: fields[1],
          sessionId: fields[2] || "zeek-main",
          params: JSON.parse(fields[3]),
        });
      } else if (fields[0] === "P") {
        const request = pending.get("processes");
        pending.delete("processes");
        request?.resolve(JSON.parse(fields[1]));
      }
    } catch (error) {
      finish("Invalid native CDP response: " + error.message);
    }
  });
  try {
    await Promise.race([
      ready,
      new Promise((_, reject) => {
        const timer = setTimeout(
          () => reject(new Error("Native WebView2 initialization timed out")),
          15000,
        );
        timer.unref();
      }),
    ]);
    await call("Emulation.setFocusEmulationEnabled", { enabled: true });
    browser = await chromium.connectOverCDP(transport, {
      timeout: 15000,
      artifactsDir: join(scratch, "browser-output"),
      noDefaults: true,
    });
    const page = browser.contexts()[0]?.pages()[0];
    if (!page)
      throw new Error("The SDK could not attach the isolated WebView2 page");
    // Downloads are cancelled by the native DownloadStarting handler; noDefaults only
    // avoids the browser-global CDP override rejected by page-scoped WebView2.
    return {
      browser,
      page,
      host_pid: child.pid,
      processes: () =>
        new Promise((resolve, reject) => {
          pending.set("processes", { resolve, reject });
          child.stdin.write("P\n");
        }),
      close: async () => {
        await browser.close();
        child.stdin.end();
      },
    };
  } catch (error) {
    child.stdin.end();
    child.kill();
    throw error;
  }
};
