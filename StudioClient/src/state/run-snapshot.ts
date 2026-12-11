import { request } from "../bridge/channel-client";
import type { CoreApi } from "./api";
import { record, records, text } from "./records";
import { snapshotExpired } from "./resource-errors";

export async function loadRunSnapshot(api: CoreApi, runId: string, signal?: AbortSignal) {
  for (let attempt = 0; ; attempt++) {
    try {
      const snapshot = record(
        (await request("getRunSnapshot", { path: { run_id: runId }, signal })).data,
      );
      for (const [key, initialLink] of Object.entries(
        record(snapshot.page_links),
      )) {
        let link = text(initialLink);
        const rows = [...records(snapshot[key])],
          seen = new Set<string>();
        while (link) {
          if (seen.has(link)) throw new Error("Repeated snapshot page link.");
          seen.add(link);
          const page = record((await api.follow(link, signal)).data);
          rows.push(...records(page.items));
          const cursor = text(page.next_cursor);
          if (!cursor) break;
          const next = new URL(link, "http://core.local");
          next.searchParams.set("cursor", cursor);
          link = next.pathname + next.search;
        }
        snapshot[key] = rows;
      }
      return snapshot;
    } catch (error) {
      if (attempt || !snapshotExpired(error)) throw error;
    }
  }
}
