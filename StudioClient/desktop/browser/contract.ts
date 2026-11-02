export interface BrowserState {
  available: boolean;
  error: string;
  screenshots?: { session_id: string; run_id: string; artifact_id: string }[];
  executions: {
    id: string;
    session_id: string;
    run_id: string;
    step: string;
    control: "automatic" | "requested" | "manual";
    viewport: { width: number; height: number };
    entry_path?: string;
  }[];
}
export function validateBrowserControl(value: unknown): {
  sessionId: string;
  executionId: string;
} {
  const input = value as { sessionId: string; executionId: string };
  if (
    !input ||
    Object.keys(input).sort().join() !== "executionId,sessionId" ||
    !input.executionId
  )
    throw new Error("Invalid browser control request.");
  validateBrowserDisplay({
    ...input,
    rectangle: { x: 0, y: 0, width: 1, height: 1 },
  });
  return input;
}
export interface BrowserDisplay {
  sessionId: string;
  executionId: string | null;
  rectangle?: { x: number; y: number; width: number; height: number };
  offset?: { x: number; y: number };
}
export function validateBrowserDisplay(value: unknown): BrowserDisplay {
  const request = value as BrowserDisplay;
  if (
    !request ||
    typeof request !== "object" ||
    Array.isArray(request) ||
    Object.keys(request).some(
      (key) =>
        !["sessionId", "executionId", "rectangle", "offset"].includes(key),
    ) ||
    typeof request.sessionId !== "string" ||
    !request.sessionId ||
    request.sessionId.length > 512 ||
    (request.executionId !== null &&
      (typeof request.executionId !== "string" ||
        !/^[a-f0-9]{48}$/.test(request.executionId)))
  )
    throw new Error("Invalid browser preview owner or execution.");
  if (request.rectangle) {
    const rectangle = request.rectangle;
    if (
      Object.keys(rectangle).sort().join() !== "height,width,x,y" ||
      Object.values(rectangle).some(
        (number) =>
          !Number.isSafeInteger(number) || number < 0 || number > 20000,
      ) ||
      rectangle.width < 1 ||
      rectangle.height < 1
    )
      throw new Error("Invalid browser preview rectangle.");
  }
  if (request.executionId && !request.rectangle)
    throw new Error("Visible browser preview needs a rectangle.");
  if (
    request.offset &&
    (Object.keys(request.offset).sort().join() !== "x,y" ||
      Object.values(request.offset).some(
        (n) => !Number.isSafeInteger(n) || n < 0 || n > 20000,
      ))
  )
    throw new Error("Invalid browser preview scroll offset.");
  return request;
}
