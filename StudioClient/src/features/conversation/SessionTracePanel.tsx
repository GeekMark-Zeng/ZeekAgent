import type { ComponentProps } from "react";
import { usePanelVisible } from "../docking/panel-visibility";
import { RunTracePanel } from "./RunTracePanel";
import { useTraceContexts } from "./use-trace-contexts";

type Props = Omit<
  ComponentProps<typeof RunTracePanel>,
  "contexts" | "contextError" | "retryContexts"
> & { sessionId: string };

export function SessionTracePanel({ sessionId, ...props }: Props) {
  const visible = usePanelVisible();
  const contexts = useTraceContexts(sessionId, visible);
  return (
    <RunTracePanel
      {...props}
      contexts={contexts.rows}
      contextError={contexts.error}
      retryContexts={contexts.retry}
      loading={props.loading || (contexts.loading && !contexts.rows.length)}
    />
  );
}
