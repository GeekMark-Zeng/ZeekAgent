import { useState } from "react";
import { operations, humanize } from "../../contracts/schema-tools";
import { useClient } from "../../state/client-context";
import { IconButton } from "../../ui";
import { Localized } from "../../i18n";
import type { OperationId } from "../../contracts/operation-types";
export function OperationMenu({
  groups,
  scope = {},
  ids,
}: {
  groups?: string[];
  scope?: Record<string, string>;
  ids?: OperationId[];
}) {
  const [open, setOpen] = useState(false);
  const { openAction } = useClient();
  const choices = operations.filter(
    (operation) =>
      (ids?.includes(operation.id) ||
        (!ids && groups?.includes(operation.group))) &&
      !["streamEvents", "completeAuthorizationCallback"].includes(operation.id),
  );
  return (
    <Localized>
      <div className="operation-menu">
        <IconButton
          icon="more"
          label="More actions"
          onClick={() => setOpen(!open)}
        />
        {open && (
          <div className="operation-popover" role="menu">
            {choices.map((operation) => (
              <button
                role="menuitem"
                key={operation.id}
                onClick={() => {
                  setOpen(false);
                  openAction({
                    operation: operation.id,
                    title: humanize(operation.id),
                    options: {
                      path: Object.fromEntries(
                        operation.parameters
                          .filter((p) => p.in === "path" && scope[p.name])
                          .map((p) => [p.name, scope[p.name]]),
                      ),
                    },
                  });
                }}
              >
                {humanize(operation.id)}
              </button>
            ))}
          </div>
        )}
      </div>
    </Localized>
  );
}
