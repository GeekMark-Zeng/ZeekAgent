import { beforeAll, describe, expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("inspector overflow in a native popup", () => {
  let result: Awaited<ReturnType<typeof measureDesktopLayout>>;
  beforeAll(async () => {
    result = await measureDesktopLayout("dock-menu");
  }, 30000);

  it("keeps the close action at the trailing edge of a narrow tab", () => {
    expect(result.closeOnRight).toBe(true);
  });

  it("preserves the leading icon on narrow inspector tabs", () => {
    expect(result.iconWidth).toBeGreaterThan(0);
  });

  it("moves the indicator inside the dock strip on keyboard selection", () => {
    expect(result.motion).toMatchObject({ moved: true });
  });

  it("settles and releases the popup after selecting an inspector tab", () => {
    expect(result.selected).toBe(true);
    expect(result.panelErrors).toBe(0);
    expect(result.overflowErrors).toBe(0);
    expect(result.released).toBe(true);
  });

  it("shows only complete tabs before and after bringing a hidden tab into view", () => {
    expect(result.before.visible).toEqual(["changes", "context", "trace"]);
    expect(result.after.visible).toContain("checkpoints");
    expect(result.before.partial).toEqual([]);
    expect(result.after.partial).toEqual([]);
  });
});
