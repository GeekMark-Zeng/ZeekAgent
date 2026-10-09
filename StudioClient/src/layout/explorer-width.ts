export const explorerWidthKey = "zeek-studio-explorer-width";
export const minimumExplorerWidth = 220;
export const maximumExplorerWidth = 480;
export const defaultExplorerWidth = 220;

export const clampExplorerWidth = (
  width: number,
  limit = maximumExplorerWidth,
) => Math.max(minimumExplorerWidth, Math.min(limit, width));

export function readExplorerWidth() {
  try {
    const saved = Number(localStorage.getItem(explorerWidthKey));
    return Number.isFinite(saved) && saved >= minimumExplorerWidth
      ? clampExplorerWidth(saved)
      : defaultExplorerWidth;
  } catch {
    return defaultExplorerWidth;
  }
}

export interface ExplorerSizing {
  width: number;
  preferred: number;
  limit: number;
  resize: (width: number) => void;
  commit: (width: number) => void;
}
