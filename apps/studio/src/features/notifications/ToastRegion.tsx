import type { CSSProperties } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { IconButton } from "../../../../../packages/design-system/ui";
import {
  toastExitDuration,
  toastLifetime,
  type ToastNotice,
} from "./use-notifications";

export function ToastRegion({
  notifications,
  dismiss,
}: {
  notifications: readonly ToastNotice[];
  dismiss: (id: number) => void;
}) {
  return (
    <div
      className="toast-region"
      style={
        {
          "--toast-lifetime": `${toastLifetime}ms`,
          "--toast-exit-duration": `${toastExitDuration}ms`,
        } as CSSProperties
      }
    >
      {notifications.map((item) => {
        const leaving = item.removeAt !== undefined;
        return (
          <div
            key={item.id}
            className="toast-slot"
            data-state={leaving ? "leaving" : "visible"}
            aria-hidden={leaving || undefined}
          >
            <div className="toast-clip">
              <div className="toast" role="status">
                <span className="toast-message">
                  <Localized>{item.message}</Localized>
                </span>
                <span className="toast-dismiss">
                  <svg
                    className="toast-countdown"
                    viewBox="0 0 32 32"
                    aria-hidden="true"
                  >
                    <circle
                      className="toast-countdown-track"
                      cx="16"
                      cy="16"
                      r="14"
                    />
                    <circle
                      className="toast-countdown-progress"
                      cx="16"
                      cy="16"
                      r="14"
                      pathLength="100"
                    />
                  </svg>
                  <IconButton
                    icon="close"
                    label="Dismiss notification"
                    disabled={leaving}
                    onClick={() => dismiss(item.id)}
                  />
                </span>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
