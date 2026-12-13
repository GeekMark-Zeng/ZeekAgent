import { beforeAll, describe, expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("resource drawer in Electron", () => {
  let view: Awaited<ReturnType<typeof measureDesktopLayout>>;
  beforeAll(async () => {
    view = await measureDesktopLayout("resource-drawer");
  }, 30000);

  it("aligns each fact value in the same readable column", () => {
    expect(view.facts).toHaveLength(2);
    expect(view.facts[0]).toEqual(view.facts[1]);
    expect(view.facts[0].width).toBeGreaterThan(180);
  });

  it("closes only the resource details when clicking their close control below the window controls", () => {
    expect(view.windowCloseRequested).toBe(false);
    expect(view.drawerVisible).toBe(false);
    expect(view.returnedToCard).toBe(true);
  });
});
