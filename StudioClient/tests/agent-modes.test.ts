import { expect, it } from "vitest";
import { agentModeOptions } from "../src/features/shared/agent-modes";

it("offers only Build and UltraBuild as built-in modes", () => {
  const options = agentModeOptions([], "deepbuild", (value) => value);
  expect(options.map((option) => option.value)).toEqual([
    "ultrabuild",
    "deepbuild",
  ]);
  expect(options.every((option) => option.icon)).toBe(true);
});
