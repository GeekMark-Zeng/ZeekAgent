import { useEffect } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { DataView } from "./DataView";
export function AuthorizationMonitor({ id }: { id: string }) {
  const { api } = useClient();
  const authorization = useQuery(
    "getAuthorization",
    { path: { authorization_id: id } },
    !!id,
  );
  useEffect(() => {
    if (authorization.row.status && authorization.row.status !== "pending")
      return;
    const timer = setInterval(() => {
      void api
        .read("getAuthorization", { path: { authorization_id: id } }, true)
        .catch(() => {});
    }, 1500);
    return () => clearInterval(timer);
  }, [api, id, authorization.row.status]);
  return (
    <>
      {authorization.error && (
        <p className="error-panel">{authorization.error.message}</p>
      )}
      <DataView value={authorization.data} />
    </>
  );
}
