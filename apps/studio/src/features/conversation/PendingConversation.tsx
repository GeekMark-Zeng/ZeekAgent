import { useEffect, useState } from "react";
import { MessageView } from "./MessageView";
import { Localized } from "../../../../../packages/design-system/i18n";
import { type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";

export function PendingConversation({
  input,
  first = true,
  accepted = false,
  createdAt,
}: {
  input: RecordValue;
  first?: boolean;
  accepted?: boolean;
  createdAt?: string;
}) {
  const [submittedAt] = useState(() => createdAt || new Date().toISOString());
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (accepted) return;
    const began = Date.now();
    const timer = setInterval(
      () => setElapsed(Math.floor((Date.now() - began) / 1000)),
      1000,
    );
    return () => clearInterval(timer);
  }, [input, accepted]);
  const label = accepted
    ? "Message accepted"
    : first
      ? "Submitting first message"
      : "Submitting message";
  return (
    <Localized>
      <div className="pending-first-message">
        <MessageView
          message={{ ...input, role: "user", created_at: submittedAt }}
        />
        <div className="submission-state" role="status" aria-label={label}>
          <Glyph name={accepted ? "check" : "send"} size={14} />
          <strong className={accepted ? "" : "activity-loading"}>
            {label}
          </strong>
          {!accepted && <span>{elapsed}s</span>}
          {!accepted && (
            <p>Waiting for the background service to accept the message</p>
          )}
          {!accepted && elapsed >= 10 && (
            <p>
              Connection or setup is taking longer than usual. Your message is
              preserved; retry will reuse the same request.
            </p>
          )}
        </div>
      </div>
    </Localized>
  );
}
