import { operations, humanize } from "../../../../../packages/client-core/settings/schema-values";
import { useClient } from "../../state/client-context";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MenuSelect } from "./MenuSelect";
import { operationIcon } from "./operation-icons";
import type { OperationId } from "../../../../../packages/client-sdk/generated/operation-types";
import { scopedAction, versionReader } from "./operation-context";
import { record } from "../../../../../packages/client-core/records";
export function OperationMenu({
  groups,
  scope = {},
  ids,
}: {
  groups?: string[];
  scope?: Record<string, string>;
  ids?: OperationId[];
}) {
  const t = useTranslation();
  const { openAction, api, notice } = useClient();
  const select = async (id: OperationId) => {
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
      ![
        "streamEvents",
        "streamWorkspaceFileEvents",
        "completeAuthorizationCallback",
        "searchMessages",
        "listAttempts",
      ].includes(operation.id),
  );
  return (
    <div className="operation-menu">
      <MenuSelect
        label="More actions"
        value=""
        icon="more"
        variant="action"
        className="menu-icon-trigger"
        options={choices.map((operation) => ({
          value: operation.id,
          label: t(humanize(operation.id)),
          icon: operationIcon(operation.id),
        }))}
        onChange={(id) => void select(id as OperationId)}
      />
    </div>
  );
}
