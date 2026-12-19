import { existsSync } from "node:fs";
import { readFile, rename, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { screen } from "electron";
import type { BrowserHost } from "../../../apps/desktop/browser/host";
import type { StudioWindow } from "../../../apps/desktop/main/window";

export function ownedPreviewCommands(root: string, window: StudioWindow, host: BrowserHost) {
  let last = 0;
  let busy = false;
  return async () => {
    const input = join(root, `preview-command-${last + 1}.json`);
    if (busy || !existsSync(input)) return;
    busy = true;
    try {
      const { serial, action, session } = JSON.parse(await readFile(input, "utf8"));
      if (serial !== last + 1) throw new Error("Unexpected preview test command sequence.");
      last = serial;
      const page = host.state().executions.find(entry => entry.session_id === session);
      if (!page) throw new Error("The selected test workspace has no original browser page.");
      if (action === "show") {
        window.showInactive();
        window.studioView.setBounds({ x: 13, y: 17, width: 800, height: 620 });
        window.studioContents.setZoomFactor(1.5);
        await host.display(session, page.id, { x: 20, y: 24, width: 240, height: 160 }, { x: 60, y: 50 });
      } else if (action === "hide") await host.display(session, page.id);
      else if (action === "inspect" || action === "finish") await host.control(session, page.id, action === "finish");
      else if (action !== "state") throw new Error("Unknown preview test command.");
      const current = host.state().executions.find(entry => entry.id === page.id);
      const output = join(root, `preview-result-${serial}`);
      const origin = window.getContentBounds();
      const expectedScreenBounds = action === "show" ? screen.dipToScreenRect(null, {
        x: origin.x + 43, y: origin.y + 53, width: 360, height: 240,
      }) : undefined;
      await writeFile(output + ".tmp", JSON.stringify({ ...current, expectedScreenBounds }));
      await rename(output + ".tmp", output + ".json");
    } finally {
      busy = false;
    }
  };
}
