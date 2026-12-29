import { app } from "electron";
import { existsSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { browserWorkerSwitch, startBrowserWorker } from "../../../apps/desktop/browser/worker";

if (process.argv.includes(browserWorkerSwitch)) {
  // The job starts at the repository root. Load the same verified SDK as
  // the parent host, even in a clean source copy without a development install.
  const sdk = resolve("desktop-resources/core-runtime/browser_sdk");
  void startBrowserWorker(sdk).then(() => {
    const root = resolve(app.getPath("userData"), "../../..");
    if (!existsSync(join(root, "exercise-stalled-worker"))) return;
    const stall = join(root, `stall-source-${process.pid}`);
    const timer = setInterval(() => {
      if (!existsSync(stall)) return;
      clearInterval(timer);
      writeFileSync(stall + ".observed", "");
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 4000);
    }, 25);
    timer.unref();
  }).catch(() => app.exit(1));
} else {
  void import("./browser-host-app");
}
