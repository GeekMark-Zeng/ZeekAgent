import { createRoot } from "react-dom/client";
import { WorkflowCanvas } from "../../src/features/workflows/WorkflowCanvas";
import { newDocument } from "../../src/features/workflows/workflow-model";
import "../../src/styles.css";

createRoot(document.getElementById("root")!).render(
  <WorkflowCanvas
    document={newDocument()}
    selected="start"
    onSelect={() => {}}
    onChange={() => {}}
  />,
);
