import { beforeAll, describe, expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

// Only a browser with real scroll clamping can reproduce a scroll event from an intermediate layout.
describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("floating composer", () => {
  let result: Awaited<ReturnType<typeof measureDesktopLayout>>;
  beforeAll(async () => {
    result = await measureDesktopLayout("draft-reading");
  }, 30000);

  it("keeps the transcript at the latest reply or the reader's chosen message during multiline edits", () => {
    expect(result.initial.top).toBeGreaterThan(0);
    expect(result.initial.gap).toBeLessThanOrEqual(1);
    expect(result.grown.editor).toBeGreaterThan(result.initial.editor);
    expect(result.grown.overflow).toBe(true);
    expect(result.grown.gap).toBeLessThanOrEqual(1);
    expect(result.edited.gap).toBeLessThanOrEqual(1);
    expect(result.reading.gap).toBeGreaterThan(100);
    expect(result.continued.top).toBe(result.reading.top);
  });

  it("scrolls messages behind the editor without covering the latest reply at the end", () => {
    expect(result.reading.behindEditor).toBe(true);
    expect(result.initial.clearance).toBeGreaterThan(0);
    expect(result.grown.clearance).toBeGreaterThan(0);
  });

  it("keeps navigation previews above the composer", () => {
    expect(result.previewClearance).toBeGreaterThan(0);
  });
});
