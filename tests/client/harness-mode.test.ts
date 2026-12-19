import { expect, it } from "vitest";
import { harnessCommand } from "../../packages/client-core/shared/harness-mode";

it.each(["/sim/repo", "/sim.txt", "C:/sim", "Use /standard", "> /sim", "`/sim`", "```\n/sim\n```",
  "    /standard", "\t/sim", "/simple", "https://example.test/sim"])("keeps quoted, code or path input %s", text => {
  expect(harnessCommand(text)).toBeUndefined();
});

it("consumes just the leading command and its separator", () => {
  expect(harnessCommand("/sim\r\n  Keep spacing\n/standard ")).toEqual({
    text: "  Keep spacing\n/standard ", mode: "sim", only: false,
  });
});
