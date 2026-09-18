import { expect, it } from "vitest";
import { initialSessionTitle } from "../src/features/conversation/draft-session";
it("uses the first meaningful line without Markdown heading markers", () => {
  expect(
    initialSessionTitle(
      "\n## Fix   the build\nKeep all existing features",
      "New session",
    ),
  ).toBe("Fix the build");
});
it("bounds long titles without splitting emoji graphemes", () => {
  const emoji = "\uD83D\uDC69\u200D\uD83D\uDCBB";
  expect(initialSessionTitle(emoji.repeat(45), "New session")).toBe(
    emoji.repeat(39) + "\u2026",
  );
});
it("uses a supplied attachment or localized fallback for empty text", () => {
  expect(initialSessionTitle("\n", "design.png")).toBe("design.png");
});
