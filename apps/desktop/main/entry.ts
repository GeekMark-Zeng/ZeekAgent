import { app } from "electron";
import { join, resolve } from "node:path";
import { browserWorkerSwitch, startBrowserWorker } from "../browser/worker";

if (process.argv.includes(browserWorkerSwitch)) {
  const resources = app.isPackaged ? process.resourcesPath : resolve(__dirname, "../desktop-resources");
  const sdk = join(resources, "core-runtime/Lib/site-packages/zeekagent/resources/browser_sdk");
  void startBrowserWorker(sdk).catch(() => app.exit(1));
} else {
  void import("./index");
}
