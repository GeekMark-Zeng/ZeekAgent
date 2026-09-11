import { useState } from "react";
import { operations, humanize } from "../../contracts/schema-tools";
import { useClient } from "../../state/client-context";
import { IconButton } from "../../ui";
import { Localized } from "../../i18n";
import type { OperationId } from "../../contracts/operation-types";
import { scopedAction, versionReader } from "./operation-context";
import { record } from "../../state/records";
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
  const { openAction, api, notice } = useClient();
  const select = async (id: OperationId) => {
    setOpen(false);
    const operation = operations.find((operation) => operation.id === id)!;
    const reader = versionReader(operation);
    try {
      const params =
        reader?.parameters.filter((parameter) => parameter.in === "path") || [];
      const resource =
        reader && params.every((parameter) => scope[parameter.name])
          ? record(
              await api.read(
                reader.id,
                {
                  path: Object.fromEntries(
                    params.map((parameter) => [
                      parameter.name,
                      scope[parameter.name],
                    ]),
                  ),
                },
                true,
              ),
            )
          : undefined;
      openAction(scopedAction(id, scope, resource));
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
      openAction(scopedAction(id, scope));
    }
  };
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
                onClick={() => void select(operation.id)}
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
