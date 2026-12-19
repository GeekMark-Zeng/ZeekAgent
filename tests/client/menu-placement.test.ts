import { expect, it } from "vitest";
import { placeMenu } from "../../contracts/ipc/menus";
import { validateMenuRequest } from "../../apps/desktop/ipc/menu-validation";

const area = { x: 0, y: 0, width: 1920, height: 1040 };
const size = { width: 260, height: 180 };
it.each([
  [400, 200, "right", "bottom", 400, 232],
  [1820, 200, "left", "bottom", 1584, 232],
  [400, 950, "right", "top", 400, 762],
  [1820, 950, "left", "top", 1584, 762],
])(
  "places a screen-edge menu at (%i, %i) in the available quadrant",
  (x, y, horizontal, vertical, left, top) => {
    expect(
      placeMenu(
        { x: Number(x), y: Number(y), width: 24, height: 24 },
        size,
        area,
      ),
    ).toEqual({
      x: left,
      y: top,
      ...size,
      horizontal,
      vertical,
    });
  },
);
it("uses the display work area even when the menu exceeds its application window", () => {
  const anchor = { x: 790, y: 590, width: 24, height: 24 };
  const popup = placeMenu(anchor, size, area);
  expect(popup.x).toBe(anchor.x);
  expect(popup.y).toBe(622);
  expect(popup.x + popup.width).toBeGreaterThan(820);
  expect(popup.y + popup.height).toBeGreaterThan(620);
});
it("honors negative monitor origins and constrains oversized menus to the work area", () => {
  const leftMonitor = { x: -1920, y: -120, width: 1920, height: 1040 };
  expect(
    placeMenu({ x: -1900, y: 0, width: 24, height: 24 }, size, leftMonitor).x,
  ).toBe(-1900);
  const popup = placeMenu(
    { x: -1900, y: 0, width: 24, height: 24 },
    { width: 3000, height: 1500 },
    leftMonitor,
  );
  expect(popup).toMatchObject({ x: -1912, y: -112, width: 1904, height: 1024 });
});
it("keeps start alignment when the menu fits without adding the trigger width", () => {
  const anchor = { x: 1650, y: 200, width: 24, height: 24 };
  expect(placeMenu(anchor, size, area)).toMatchObject({
    x: anchor.x,
    horizontal: "right",
    vertical: "bottom",
  });
});
it.each([200, 950])(
  "aligns a trigger-width menu with its field at y=%i",
  (y) => {
    const anchor = { x: 400, y, width: size.width, height: 24 };
    expect(placeMenu(anchor, size, area).x).toBe(anchor.x);
  },
);
const request = {
  action: "configure",
  popupId: "12345678-1234-1234-1234-123456789012",
  sourceId: null,
  anchor: { x: 400, y: 200, width: 24, height: 24 },
  size,
  closeOnBlur: true,
  focusable: true,
};
it("admits only bounded menu geometry and owned UUID identities", () => {
  expect(validateMenuRequest(request)).toEqual(request);
  for (const invalid of [
    { ...request, popupId: "other-window" },
    { ...request, sourceId: "other-window" },
    { ...request, url: "https://example.com" },
    { ...request, webPreferences: { sandbox: false } },
    { ...request, size: { ...size, width: 0 } },
    { ...request, anchor: { ...request.anchor, x: Infinity } },
    { ...request, anchor: { ...request.anchor, screen: true } },
    { ...request, focusable: "yes" },
  ])
    expect(() => validateMenuRequest(invalid)).toThrow();
});
