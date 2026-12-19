import { beforeEach, expect, it, vi } from "vitest";

const bridge = vi.hoisted(() => ({ nativeRequest: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { listSystemFonts } from "../../packages/desktop-bridge/system-fonts";

beforeEach(() => vi.resetAllMocks());

it("requests installed family names through the desktop Channel", async () => {
  const controller = new AbortController();
  bridge.nativeRequest.mockResolvedValue({
    type: "response",
    response: { data: { families: ["Arial", "Maple Mono NF CN"] } },
  });
  await expect(listSystemFonts(controller.signal)).resolves.toEqual([
    "Arial",
    "Maple Mono NF CN",
  ]);
  expect(bridge.nativeRequest).toHaveBeenCalledWith(
    "list_system_fonts",
    {},
    { signal: controller.signal },
  );
});

it("rejects malformed inventories instead of treating them as installed fonts", async () => {
  bridge.nativeRequest.mockResolvedValue({
    type: "response",
    response: { data: { families: ["Arial", { family: "Corrupt" }] } },
  });
  await expect(listSystemFonts()).rejects.toThrow(
    "Invalid installed font response.",
  );
});

it("preserves a native font lookup failure for the appearance page", async () => {
  const failure = new Error(
    "The installed font lookup could not be completed.",
  );
  bridge.nativeRequest.mockRejectedValue(failure);
  await expect(listSystemFonts()).rejects.toBe(failure);
});
