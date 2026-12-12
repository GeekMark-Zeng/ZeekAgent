import type { ReactNode } from "react";

export type Entry = {
  id: string;
  time: string;
  body: ReactNode;
  goal?: string;
  revision?: number;
  pending?: boolean;
  groupedReply?: string;
};

const messageGap = 5 * 60 * 1000;

export function conversationTimeline(items: Entry[]) {
  const dated = items.map(entry => ({ entry, date: new Date(entry.time) }));
  dated.sort((a, b) => (a.date.getTime() || 0) - (b.date.getTime() || 0));
  const entries: Entry[] = [];
  const dividers = new Map<string, string>();
  const visibleIds = new Map<string, Entry>();
  let previous: Date | undefined;
  for (const { entry, date } of dated) {
    entries.push(entry);
    visibleIds.set(entry.id, entry);
    if (entry.groupedReply) visibleIds.set(entry.groupedReply, entry);
    if (!Number.isFinite(date.getTime())) continue;
    if (!previous || date.getTime() - previous.getTime() >= messageGap ||
      date.toDateString() !== previous.toDateString()) dividers.set(entry.id, entry.time);
    previous = date;
  }
  return { entries, dividers, visibleIds };
}
