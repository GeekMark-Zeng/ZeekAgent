import { nativeRequest } from "./channel-client";

export async function listSystemFonts(signal?: AbortSignal): Promise<string[]> {
  const event = await nativeRequest("list_system_fonts", {}, { signal });
  if (event.type !== "response")
    throw new Error("Unexpected installed font response.");
  const data = event.response.data as { families?: unknown } | null;
  if (
    !Array.isArray(data?.families) ||
    !data.families.every((family) => typeof family === "string")
  )
    throw new Error("Invalid installed font response.");
  return data.families;
}
