import { expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "keeps the graph in frame on resize until a manual zoom, then follows Fit View again",
  async () => {
    const view = await measureDesktopLayout("workflow-viewport");
    expect(view.start.visible).toBe(2);
    expect(view.compact.viewport).toBe(390);
    expect(view.compact.visible).toBe(2);
    expect(view.compact.nodeWidth).toBeLessThan(view.start.nodeWidth);
    expect(view.manual.nodeWidth).toBeGreaterThan(view.compact.nodeWidth);
    expect(view.resized.nodeWidth).toBeCloseTo(view.manual.nodeWidth, 1);
    expect(view.fit.visible).toBe(2);
    expect(view.fit.nodeWidth).toBeGreaterThan(view.resized.nodeWidth);
    expect(view.restored.visible).toBe(2);
    expect(view.restored.nodeWidth).toBeCloseTo(view.compact.nodeWidth, 1);
  },
  30000,
);
