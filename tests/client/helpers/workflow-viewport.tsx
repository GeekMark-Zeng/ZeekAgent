import { createRoot } from "react-dom/client";
import { WorkflowCanvas } from "../../../apps/studio/src/features/workflows/WorkflowCanvas";
import { newDocument } from "../../../apps/studio/src/features/workflows/workflow-model";
import "../../../apps/studio/src/styles.css";

createRoot(document.getElementById("root")!).render(
  <WorkflowCanvas
    document={newDocument()}
    selected="start"
    onSelect={() => {}}
    onChange={() => {}}
  />,
);
