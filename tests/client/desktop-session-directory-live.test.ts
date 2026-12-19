import { expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "anchors the visible session across earlier-group insertions even after scrolling back during a request",
  async () => {
    const result = await measureDesktopLayout("session-directory");
    expect(result.initial).toEqual(["first", "fill"]);
    expect(result.deltas).toEqual([0, 0]);
    expect(result.calls).toEqual(["first", "fill", "older", "last"]);
    expect(result.unique).toBe(71);
  },
  30000,
);
