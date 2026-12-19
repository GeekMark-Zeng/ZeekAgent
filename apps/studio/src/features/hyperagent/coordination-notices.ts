import { useQuery } from "../../state/queries";
import { number } from "../../../../../packages/client-core/records";

export type NoticeFocus =
  | { kind: "target"; id: string }
  | { kind: "input"; id: string; revision: number }
  | { kind: "delivery"; id: string; revision: number };

export function useNoticeCounts() {
  const count = useQuery(
    "listHyperNotifications",
    { query: { limit: 0, include_reminder_count: true } },
  );
  const unread = count.loaded && !count.error ? number(count.row.unread_count) : 0;
  const reminders = typeof count.row.reminder_count === "number" ? Math.min(unread, count.row.reminder_count) : unread;
  return { unread, reminders };
}

export const noticeTitles: Record<string, string> = {
  approval: "Approval requested",
  question: "Workspace question",
  workspace_choice: "Choose a workspace",
  blocked: "Workspace needs attention",
  stage: "Workspace results",
  final: "Delivery receipt",
  workspace_report: "Decision requested",
};
export const noticeActions: Record<string, string> = {
  approval: "Review approval",
  question: "Open question",
  target: "Choose a workspace",
  run: "Open session",
  working_copy: "View workspace preparation",
};

export type OpenNoticeObjective = (goal: string, focus: NoticeFocus) => void;
