export type HarnessMode = "standard" | "sim";

export function harnessMode(value: unknown): HarnessMode | undefined {
  return value === "standard" || value === "sim" ? value : undefined;
}

export function harnessCommand(value: string) {
  // Four spaces and a tab introduce indented code. Only consume one separator.
  const match = /^ {0,3}\/(standard|sim)(?:\r\n|[ \n\r\t]|$)/.exec(value);
  const mode = harnessMode(match?.[1]);
  if (!match || !mode) return;
  const text = value.slice(match[0].length);
  return { mode, text, only: !text.trim() };
}

export function harnessLabel(mode: HarnessMode) {
  return mode === "sim" ? "Sim" : "Standard mode";
}

export const simUnavailable = "Sim is unavailable on this service. Select Standard for a new task.";
export const standardHint = "Start with common tools and allow parallel agents.";
export const simHint = "One agent chooses its tools, checks and fixes. No independent review.";
