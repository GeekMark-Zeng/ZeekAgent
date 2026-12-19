import { chooseDirectory } from "../../../../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import type { CoreApi } from "../../../../../packages/client-core/api";
import { record, text } from "../../../../../packages/client-core/records";

function pathKey(path: string) {
  const windows = /^[a-z]:[/\\]|^\\\\/.test(path.toLowerCase());
  const normalized = windows ? path.replaceAll("\\", "/").toLowerCase() : path;
  return normalized.replace(/\/+$/, "") || "/";
}

// Keep the chosen path intact; comparison only avoids duplicate registrations.
export async function openWorkspace(api: CoreApi, isCurrent: () => boolean) {
  const directory = await chooseDirectory();
  if (!directory || !isCurrent()) return null;
  const findExisting = async () => {
    const rows = await api.list("listWorkspaces");
    return rows.find(
      (row) => pathKey(text(row.root_path)) === pathKey(directory),
    );
  };
  const existing = await findExisting();
  if (!isCurrent()) return null;
  if (existing) return existing;
  try {
    const response = await api.mutate("createWorkspace", {
      body: { root_path: directory },
    });
    return isCurrent() ? record(response.data) : null;
  } catch (error) {
    if (!isCurrent()) return null;
    // Another window may register the same folder while the picker is open.
    if (error instanceof ServiceError && error.detail.status === 409) {
      const concurrent = await findExisting();
      if (!isCurrent()) return null;
      if (concurrent) return concurrent;
    }
    throw error;
  }
}
