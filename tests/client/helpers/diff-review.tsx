import { createRoot } from "react-dom/client";
import { DiffReview } from "../../../apps/studio/src/features/changes/DiffReview";
import { TooltipLayer } from "../../../apps/studio/src/TooltipLayer";
import type { DiffRow } from "../../../packages/client-core/changes/review-layout";
import "../../../apps/studio/src/styles.css";
import "../../../apps/studio/src/features/changes/changes-panel.css";

localStorage.setItem("studio-diff-layout", JSON.stringify({ split: true }));
const rows: DiffRow[] = [
  { kind: "removed", content: "old".repeat(22), number: 1 },
  { kind: "added", content: "const veryLongName = " + "value + ".repeat(16) + "1", number: 1 },
  { kind: "added", content: "inserted", number: 2 },
  ...Array.from({ length: 350 }, (_, i) => ({
    kind: "normal" as const,
    content: "line " + i,
    number: i + 3,
  })),
  { kind: "normal", content: "last line ".repeat(65), number: 353 },
];
createRoot(document.getElementById("root")!).render(
  <div className="change-details" style={{ height: "100vh" }}>
    <TooltipLayer />
    <DiffReview
      first={{
        rows,
        view: "diff",
        comparison_status: "ready",
        total_rows: rows.length,
        offset: 0,
        document_id: "test",
        page_size: rows.length,
      }}
      operation="getRunChangeDiff"
      options={{ query: { path: "file.ts" } }}
      onRefresh={() => {}}
    />
  </div>,
);
