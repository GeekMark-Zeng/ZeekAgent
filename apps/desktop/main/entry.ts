import { app, dialog } from "electron";
import { join, resolve } from "node:path";
import { ServiceError } from "../../../packages/client-sdk/protocol";
import { browserWorkerSwitch, startBrowserWorker } from "../browser/worker";

if (process.argv.includes(browserWorkerSwitch)) {
  const resources = app.isPackaged ? process.resourcesPath : resolve(__dirname, "../desktop-resources");
  const sdk = join(resources, "core-runtime/browser_sdk");
  void startBrowserWorker(sdk).catch(() => app.exit(1));
} else {
  void import("./index").catch((error: unknown) => {
    if (!(error instanceof ServiceError) || error.code !== "invalid_profile") throw error;
    // There is no safe profile for diagnostic logs or Chromium state yet.
    dialog.showErrorBox("ZeekAgent Studio", error.message);
    app.exit(1);
  });
}
