import { expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "keeps paired lines aligned and virtualized while toggling wrapping and scrolling either pane",
  async () => {
    const { initial, wrapped, scroll, end, tipVisible, bottomGap } =
      await measureDesktopLayout("diff-review");
    expect(initial.overflow).toBeGreaterThan(0);
    expect(initial.offset).toBeLessThanOrEqual(1);
    expect(wrapped.overflow).toBe(0);
    expect(wrapped.offset).toBeLessThanOrEqual(1);
    expect(wrapped.height).toBeLessThan(wrapped.viewport);
    expect(wrapped.count).toBeLessThan(80);
    expect(scroll).toEqual([900, 900]);
    expect.soft(end.left).toBeGreaterThan(0);
    expect.soft(end.gap).toBeLessThanOrEqual(1);
    expect.soft(tipVisible).toBe(true);
    expect.soft(bottomGap).toBeLessThanOrEqual(1);
  },
  30000,
);
