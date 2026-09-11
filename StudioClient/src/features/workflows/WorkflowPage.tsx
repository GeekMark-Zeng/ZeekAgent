import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { Button, SectionTitle } from "../../ui";
import { OperationMenu } from "../shared/OperationMenu";
import { DataView } from "../shared/DataView";
import { Localized } from "../../i18n";
export function WorkflowPage() {
  const query = useQuery("listWorkflows");
  const { openAction } = useClient();
  return (
    <Localized>
      <section className="workflow-page">
        <SectionTitle
          eyebrow="ORCHESTRATE WITH INTENT"
          title="Workflows"
          description="Compose repeatable flows. Inspect every step."
          actions={
            <>
              <OperationMenu groups={["Workflows", "Debug"]} />
              <Button
                primary
                icon="plus"
                onClick={() => openAction({ operation: "createWorkflow" })}
              >
                New workflow
              </Button>
            </>
          }
        />
        <DataView value={query.data} />
      </section>
    </Localized>
  );
}
