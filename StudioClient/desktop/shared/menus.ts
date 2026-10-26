export interface MenuRect {
  x: number;
  y: number;
  width: number;
  height: number;
}
export interface MenuSize {
  width: number;
  height: number;
}
export interface MenuPlacement extends MenuRect {
  horizontal: "right" | "left";
  vertical: "bottom" | "top";
}
export function placeMenu(
  anchor: MenuRect,
  size: MenuSize,
  area: MenuRect,
  gap = 8,
  padding = 8,
): MenuPlacement {
  const width = Math.max(1, Math.min(size.width, area.width - padding * 2));
  const height = Math.max(1, Math.min(size.height, area.height - padding * 2));
  const right = anchor.x + anchor.width + gap;
  const bottom = anchor.y + anchor.height + gap;
  const fitsRight = right + width <= area.x + area.width - padding;
  const fitsBelow = bottom + height <= area.y + area.height - padding;
  const clamp = (
    value: number,
    start: number,
    extent: number,
    length: number,
  ) =>
    Math.max(
      start + padding,
      Math.min(value, start + extent - padding - length),
    );
  return {
    x: clamp(
      fitsRight ? right : anchor.x - gap - width,
      area.x,
      area.width,
      width,
    ),
    y: clamp(
      fitsBelow ? bottom : anchor.y - gap - height,
      area.y,
      area.height,
      height,
    ),
    width,
    height,
    horizontal: fitsRight ? "right" : "left",
    vertical: fitsBelow ? "bottom" : "top",
  };
}

export interface MenuConfiguration {
  action: "configure";
  popupId: string;
  sourceId: string | null;
  anchor: MenuRect;
  size: MenuSize;
  closeOnBlur: boolean;
  focusable: boolean;
}
export type MenuRequest =
  MenuConfiguration | { action: "show" | "close"; popupId: string };
export interface MenuSurfaceInfo {
  popupId: string;
  url: string;
  frameName: string;
  width: number;
  height: number;
}
export interface DesktopMenus {
  configure(request: MenuConfiguration): Promise<MenuSurfaceInfo>;
  show(popupId: string): Promise<void>;
  close(popupId: string): Promise<void>;
  onClosed(callback: (popupId: string) => void): () => void;
}
