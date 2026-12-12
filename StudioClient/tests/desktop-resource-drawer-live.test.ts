import { expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "closes only the resource details when clicking their close control below the window controls",
  async () => {
    const view = await measureDesktopLayout("resource-drawer");
    expect(view.windowCloseRequested).toBe(false);
    expect(view.drawerVisible).toBe(false);
    expect(view.returnedToCard).toBe(true);
  },
  30000,
);
