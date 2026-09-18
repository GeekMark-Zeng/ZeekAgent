import { nativeRequest } from "./channel-client";

export type DirectoryStatus =
  "available" | "missing" | "inaccessible" | "unknown";
export interface WorkspaceDirectory {
  workspace_id: string;
  root_path: string;
}
export interface WorkspaceDirectoryResult extends WorkspaceDirectory {
  status: DirectoryStatus;
}
export async function inspectWorkspaceDirectories(
  directories: WorkspaceDirectory[],
  signal: AbortSignal,
) {
  const results: WorkspaceDirectoryResult[] = [];
  for (let start = 0; start < directories.length; start += 200) {
    const event = await nativeRequest(
      "inspect_workspace_directories",
      { directories: directories.slice(start, start + 200) },
      { signal },
    );
    if (event.type !== "response")
      throw new Error("Unexpected workspace directory response.");
    results.push(
      ...(event.response.data as { items: WorkspaceDirectoryResult[] }).items,
    );
  }
  return results;
}
