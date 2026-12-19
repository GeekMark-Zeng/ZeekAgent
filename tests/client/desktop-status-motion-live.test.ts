import { beforeAll, describe, expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("desktop progress feedback", () => {
  let result: Awaited<ReturnType<typeof measureDesktopLayout>>;
  beforeAll(async () => {
    result = await measureDesktopLayout("status-motion");
  }, 30000);

  it.each([
    "session", "agent", "directory", "task", "search", "changes", "browser", "caret", "preview", "text", "toast",
  ])(
    "keeps %s feedback moving under both motion preferences",
    key => {
      expect(result.normal[key]).toBe(true);
      expect(result.reduced[key]).toBe(true);
    },
  );
  it("keeps the refresh indicator visible while blocking duplicate clicks", () => {
    expect(result.refreshing).toEqual({ disabled: true, opacity: "1" });
  });
  it("stops continuous feedback when work finishes", () => {
    expect(result.stopped).toBe(true);
  });
});
