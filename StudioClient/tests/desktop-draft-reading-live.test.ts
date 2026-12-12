import { expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

// Only a browser with real scroll clamping can reproduce a scroll event from an intermediate layout.
it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "keeps the transcript at the latest reply or the reader's chosen message during multiline edits",
  async () => {
    const result = await measureDesktopLayout("draft-reading");
    expect(result.initial.top).toBeGreaterThan(0);
    expect(result.initial.gap).toBeLessThanOrEqual(1);
    expect(result.grown.editor).toBeGreaterThan(result.initial.editor);
    expect(result.grown.overflow).toBe(true);
    expect(result.grown.gap).toBeLessThanOrEqual(1);
    expect(result.edited.gap).toBeLessThanOrEqual(1);
    expect(result.reading.gap).toBeGreaterThan(100);
    expect(result.continued.top).toBe(result.reading.top);
  },
  30000,
);
