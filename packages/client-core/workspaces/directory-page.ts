import type { Request } from "../../client-sdk/transport";
import { record, records, type RecordValue } from "../records";
import { snapshotExpired } from "../resource-errors";

export type DirectoryOperation = "listWorkspaces" | "listSessions";

function append(items: RecordValue[], seen: Set<unknown>, page: RecordValue, query: RecordValue) {
  if (
    !Array.isArray(page.items) ||
    (query.cursor && (page.snapshot_cursor !== query.snapshot_cursor || page.next_cursor === query.cursor)) ||
    (!page.items.length && page.next_cursor)
  )
    throw new Error("The resource list changed. Refresh and try again.");
  for (const item of records(page.items)) {
    if (!item.id || seen.has(item.id)) throw new Error("The resource list changed. Refresh and try again.");
    seen.add(item.id);
    items.push(item);
  }
}

// Expired snapshots cannot be mixed. Rebuild only the visible depth plus one
// page, keeping the previous list mounted until the replacement is complete.
async function restoreDirectory(request: Request, operation: DirectoryOperation, depth: number, current: () => boolean) {
  const items: RecordValue[] = [];
  const seen = new Set<unknown>();
  let page: RecordValue = {};
  do {
    const cursor = page.next_cursor;
    const query = cursor ? { cursor, snapshot_cursor: page.snapshot_cursor } : {};
    page = record((await request(operation, cursor ? { query } : {})).data);
    if (!current()) return;
    append(items, seen, page, query);
  } while (page.next_cursor && items.length <= depth);
  const data = { ...page, items };
  return { data, newRows: data };
}

export async function nextDirectoryPage(
  request: Request,
  operation: DirectoryOperation,
  initial: RecordValue,
  current: () => boolean,
) {
  const query = { cursor: initial.next_cursor, snapshot_cursor: initial.snapshot_cursor };
  let page: RecordValue;
  try {
    page = record((await request(operation, { query })).data);
  } catch (error) {
    if (!current()) return;
    if (!snapshotExpired(error)) throw error;
    return restoreDirectory(request, operation, records(initial.items).length, current);
  }
  if (!current()) return;
  const items = records(initial.items);
  append(items, new Set(items.map((item) => item.id)), page, query);
  return { data: { ...page, items }, newRows: page };
}
