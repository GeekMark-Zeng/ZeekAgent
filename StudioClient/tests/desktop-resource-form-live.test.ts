import { beforeAll, describe, expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("resource dialog layout in Electron", () => {
  let view: Awaited<ReturnType<typeof measureDesktopLayout>>;
  beforeAll(async () => {
    view = await measureDesktopLayout("resource-form");
  }, 30000);

  it("aligns the optional description with the server name", () => {
    expect(view.initial.name).toEqual(view.initial.description);
  });
  it("aligns environment keys and values with the command columns", () => {
    expect(view.initial.key).toEqual(view.initial.left);
    expect(view.initial.value).toEqual(view.initial.argument);
    expect(view.initial.value).toEqual(view.initial.command);
  });
  it("tabs straight from the server name into its editable description", () => {
    expect(view.tabbed).toBe(true);
  });
  it("aligns suggestions with both sides of the editable field", () => {
    expect(view.reference.left).toBe(view.reference.inputLeft);
    expect(view.reference.width).toBe(view.reference.inputWidth);
  });
  it("keeps the form when Escape dismisses reference search", () => {
    expect(view.retained).toBe(true);
  });
  it("stacks controls within the available dialog width at large font sizes", () => {
    expect(view.compact.overflow).toBe(0);
    expect(view.compact.stacked).toBe(true);
    expect(view.compact.width).toBe(view.compact.promptWidth);
  });
  it("keeps workspace actions on screen when the full project path needs scrolling", () => {
    expect(view.workspace).toEqual({ scrollable: true, footerVisible: true });
  });
});
