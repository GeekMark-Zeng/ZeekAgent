import { beforeAll, describe, expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("native tab and model controls", () => {
  let result: Awaited<ReturnType<typeof measureDesktopLayout>>;
  beforeAll(async () => {
    result = await measureDesktopLayout("tab-motion");
  }, 30000);
  it("keeps the model card height constant throughout a probe", () => {
    expect(new Set(result.heights).size).toBe(1);
  });
  it("slides across horizontal, vertical and segmented strips and lands on the selected control", () => {
    expect(result.moves).toEqual(Array(4).fill({ moved: true, aligned: true }));
  });
  it("tracks the latest selection after a rapid switch and a resize", () => {
    expect(result.retargeted).toBe(true);
  });
  it("respects reduced motion", () => {
    expect(result.reduced).toBe("0s");
  });
});
