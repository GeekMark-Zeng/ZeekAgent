import { useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import { ProviderEditorDialog } from "./ProviderEditorDialog";

export function ProviderEditDialog() {
  const { dialog, closeDialog, endpoint } = useClient();
  const [origin] = useState(endpoint);
  const id = text(dialog?.options?.path?.provider_id);
  const query = useQuery(
    "getProvider",
    { path: { provider_id: id } },
    !!id && endpoint === origin,
  );
  if (query.row.id && endpoint === origin)
    return <ProviderEditorDialog provider={query.row} />;
  return (
    <Localized>
      <div className="modal-backdrop">
        <section
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label="Edit provider"
        >
          <header>
            <h2>Edit provider</h2>
          </header>
          <div className="modal-body">
            <p role={query.error ? "alert" : "status"}>
              {endpoint !== origin
                ? "The service connection changed. Reopen this form before continuing."
                : query.error?.message || "Loading provider…"}
            </p>
          </div>
          <footer>
            <Button onClick={closeDialog}>Close</Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
