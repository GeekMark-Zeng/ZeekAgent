import type { OperationId } from "../../../../../packages/client-sdk/generated/operation-types";
import type { RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import { useClient } from "../../state/client-context";
import { record } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
export function LoadMore({
  operation,
  options = {},
  data,
}: {
  operation: OperationId;
  options?: RequestOptions;
  data: unknown;
}) {
  const { api, notice } = useClient();
  const row = record(data);
  return row.next_cursor ? (
    <Button
      icon="down"
      onClick={() =>
        void api
          .list(operation, options)
          .then((items) =>
            api.set(operation, options, { ...row, items, next_cursor: null }),
          )
          .catch((error) => notice(error.message))
      }
    >
      Load more
    </Button>
  ) : null;
}
